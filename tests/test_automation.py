"""Schedules, notifications, the quality gate, the command line and the MCP server."""
import hashlib
import hmac
import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mcp
import pytest
from bugpilot_api import main
from bugpilot_cli import github
from bugpilot_cli import main as cli
from bugpilot_cli.client import Client, Problem
from bugpilot_cli.mcp_server import build
from bugpilot_core import notifications
from bugpilot_core.config import Settings
from bugpilot_core.database import Base, Channel, Delivery, Execution, Run, Schedule, Store
from bugpilot_core.lifecycle import claim, finish
from bugpilot_core.notifications import MAX_ATTEMPTS, deliver
from bugpilot_core.schedules import ScheduleInput, next_time, run_due
from conftest import add_operator
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import ValidationError

TOKEN = "x" * 32


@pytest.fixture
def receiver():
    """Records what it is sent. Answers with the next status in `answers`, else 200."""
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            server.got.append((self.command, self.path, dict(self.headers), data))
            body = json.dumps(server.replies.get((self.command, self.path.split("?")[0]), {}))
            self.send_response(server.answers.pop(0) if server.answers else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        do_GET = do_POST = do_PATCH = handle_any

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.got, server.answers, server.replies = [], [], {}
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def api(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store, TOKEN)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins="*", artifact_dir=tmp_path,
        session_state_encryption_key=Fernet.generate_key().decode(),
        web_origin="https://bugpilot.example"))
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: None)
    with TestClient(main.app) as made:
        made.headers["Authorization"] = f"Bearer {TOKEN}"
        made.store = store
        yield made
    store.engine.dispose()


CHECK = {"kind": "api", "requests": [{"path": "/", "assertions": [{"type": "status", "value": 200}]}]}


def setup(api, status="approved"):
    project = api.post("/projects", json={"name": "Shop", "url": "http://localhost:3001"}).json()["id"]
    case = api.post(f"/projects/{project}/tests",
                    json={"title": "Start", "spec": CHECK, "status": status}).json()["id"]
    return project, case


def end(store, run_id, results=(), **report):
    """End a run as the worker does, with the given results."""
    assert claim(store, run_id, 0, "worker")
    with store.session.begin() as session:
        for case_id, status in results:
            session.add(Execution(run_id=run_id, case_id=case_id, case_version=1, status=status))
    assert finish(store, run_id, "worker", {"status": "completed", **report})


FINDING = {"id": "f1", "title": "Coupon counts @twice <b>", "severity": "high", "status": "verified",
           "category": "functional", "evidence": []}


def test_gate_fails_for_defects_and_for_missing_answers(api):
    project, case = setup(api)

    def verdict(results=(), query="", **report):
        run = api.post("/test-runs", json={"project_id": project}).json()["run_id"]
        end(api.store, run, results, **report)
        return api.get(f"/runs/{run}/gate{query}").json()

    assert verdict([(case, "passed")])["result"] == "passed"
    assert "1 failed: Start" in verdict([(case, "failed")])["reasons"]
    assert verdict([(case, "blocked")])["result"] == "failed"
    assert verdict([(case, "blocked")], "?allow_blocked=true")["result"] == "passed"
    assert verdict(status="interrupted")["result"] == "incomplete"
    assert verdict(findings=[FINDING])["result"] == "failed"
    assert verdict(findings=[FINDING], query="?fail_on=critical")["result"] == "passed"
    assert verdict(findings=[{**FINDING, "status": "unverified"}])["result"] == "passed"
    found = api.get("/findings").json()[0]["id"]
    api.patch(f"/findings/{found}", json={"status": "false_positive"})
    assert verdict(findings=[FINDING])["result"] == "passed"


def test_schedules_follow_the_local_clock():
    before = datetime(2026, 3, 28, 12, tzinfo=UTC)
    first = next_time("0 6 * * *", "Europe/Berlin", before)
    second = next_time("0 6 * * *", "Europe/Berlin", first)
    assert first == datetime(2026, 3, 29, 4, tzinfo=UTC)  # Summer time began that night.
    assert second == datetime(2026, 3, 30, 4, tzinfo=UTC)
    for bad in ({"cron": "* * * * *"}, {"cron": "0 25 * * *"}, {"cron": "@daily"},
                {"cron": "0 6 * * *", "timezone": "Mars/Base"}):
        with pytest.raises(ValidationError):
            ScheduleInput(name="x", **bad)


def test_schedule_starts_once_and_never_overlaps(api):
    project, _ = setup(api)
    path = f"/projects/{project}/schedules"
    made = api.post(path, json={"name": "Nightly", "cron": "0 3 * * *"}).json()
    assert api.post(path, json={"name": "Nightly", "cron": "0 3 * * *"}).status_code == 409
    assert run_due(api.store, main.settings) == []

    late = datetime.now(UTC) + timedelta(days=5)  # Five missed nights start one run.
    started = run_due(api.store, main.settings, late)
    assert len(started) == 1
    assert run_due(api.store, main.settings, late) == []
    assert api.get(f"/runs/{started[0]}/summary").json()["objective"] == "Scheduled: Nightly"

    assert run_due(api.store, main.settings, late + timedelta(days=1)) == []
    view = api.get(path).json()[0]
    assert "had not ended" in view["note"]
    end(api.store, started[0])
    assert len(run_due(api.store, main.settings, late + timedelta(days=2))) == 1
    assert api.delete(f"/schedules/{made['id']}").status_code == 200


def test_schedule_reports_why_it_could_not_start(api):
    project, _ = setup(api, status="draft")
    suite = api.post(f"/projects/{project}/suites", json={"name": "Empty"}).json()["id"]
    path = f"/projects/{project}/schedules"
    made = api.post(path, json={"name": "A", "cron": "0 3 * * *", "suite_id": suite}).json()
    assert api.delete(f"/suites/{suite}").status_code == 409
    later = datetime.now(UTC) + timedelta(days=1)
    assert run_due(api.store, main.settings, later) == []
    view = api.get(path).json()[0]
    assert "no approved tests" in view["note"]
    with api.store.session() as session:
        assert session.get(Schedule, made["id"]).next_run_at.replace(tzinfo=UTC) > later
    assert api.post(path, json={"name": "B", "cron": "0 3 * * *", "suite_id": "x"}).status_code == 422


def test_notifications_are_signed_retried_and_keep_the_address_secret(api, receiver):
    project, case = setup(api)
    path = f"/projects/{project}/notifications"
    hook = api.post(path, json={"name": "CI", "url": receiver.url + "/hook/key123", "secret": "s3"})
    assert "key123" not in hook.text and "s3\"" not in hook.text
    api.post(path, json={"name": "Chat", "kind": "slack", "url": receiver.url + "/chat"})

    def run(results, **report):
        run_id = api.post("/test-runs", json={"project_id": project}).json()["run_id"]
        end(api.store, run_id, results, **report)
        return run_id

    run([(case, "passed")])
    assert deliver(api.store, main.settings) == 0  # Good news is not sent by default.
    receiver.answers = [500]
    run_id = run([(case, "failed")], findings=[FINDING])
    assert deliver(api.store, main.settings) == 1
    with api.store.session.begin() as session:
        waiting = session.query(Delivery).filter_by(status="pending").one()
        assert waiting.last_error == "It answered 500"
        waiting.available_at = datetime.now(UTC) - timedelta(seconds=1)
    assert deliver(api.store, main.settings) == 1

    _, _, headers, data = [item for item in receiver.got if item[1] == "/hook/key123"][-1]
    wanted = hmac.new(b"s3", headers["X-BugPilot-Timestamp"].encode() + b"." + data, hashlib.sha256)
    assert headers["X-BugPilot-Signature"] == f"sha256={wanted.hexdigest()}"
    message = json.loads(data)
    assert (message["gate"], message["run_id"]) == ("failed", run_id)
    assert message["new_findings"][0]["title"] == FINDING["title"]
    chat = json.loads([item for item in receiver.got if item[1] == "/chat"][-1][3])["text"]
    assert "&lt;b&gt;" in chat and f"https://bugpilot.example/runs/{run_id}" in chat


def test_a_failing_notification_does_not_keep_a_run_from_ending(api, monkeypatch):
    project, case = setup(api)
    run = api.post("/test-runs", json={"project_id": project}).json()["run_id"]

    def broken(*_):
        raise RuntimeError("no")

    monkeypatch.setattr(notifications, "_announce", broken)
    end(api.store, run, [(case, "passed")])
    assert api.get(f"/runs/{run}/summary").json()["status"] == "completed"


def test_unreachable_or_forbidden_receivers_give_up(api):
    project, _ = setup(api)
    made = api.post(f"/projects/{project}/notifications", json={
        "name": "Own database", "url": "http://localhost:5432/secretpath"}).json()
    assert api.post(f"/notifications/{made['id']}/test").status_code == 202
    for _ in range(MAX_ATTEMPTS):
        assert deliver(api.store, main.settings) == 0
        with api.store.session.begin() as session:
            session.query(Delivery).one().available_at = datetime.now(UTC) - timedelta(seconds=1)
    last = api.get(f"/projects/{project}/notifications").json()[0]["last_delivery"]
    assert (last["status"], last["attempts"]) == ("failed", MAX_ATTEMPTS)
    assert "may not open" in last["last_error"] and "secretpath" not in last["last_error"]
    with api.store.session() as session:
        assert "secretpath" not in session.query(Channel).one().target
    assert api.delete(f"/projects/{project}").status_code == 200


@pytest.fixture
def client(api, monkeypatch):
    made = Client(token=TOKEN)
    made.http = api
    monkeypatch.setattr(cli, "Client", lambda: made)
    return made


def ending(api, monkeypatch, results, **report):
    """Let every started run end at once."""
    original = Client.wait

    def wait(self, run_id, seconds, tell=lambda _: None, every=0.0):
        with api.store.session() as session:
            queued = session.get(Run, run_id).status == "queued"
        if queued:
            end(api.store, run_id, results, **report)
        return original(self, run_id, seconds, tell, 0)

    monkeypatch.setattr(Client, "wait", wait)


def test_command_line_writes_reports_and_answers_with_its_exit_code(
    api, client, monkeypatch, tmp_path, capsys,
):
    _, case = setup(api)
    ending(api, monkeypatch, [(case, "failed")])
    files = [tmp_path / "out" / name for name in ("r.xml", "r.json", "r.md")]
    code = cli.main(["test", "shop", "--junit", str(files[0]), "--json", str(files[1]),
                     "--markdown", str(files[2])])
    assert code == cli.FAILED
    assert '<failure' in files[0].read_text()
    assert json.loads(files[1].read_text())["gate"]["result"] == "failed"
    assert "| Start | failed |" in files[2].read_text()
    captured = capsys.readouterr()
    assert captured.out == "" and "1 failed: Start" in captured.err
    assert cli.main(["test", "Shop", "--max-failed", "1"]) == cli.PASSED
    assert cli.main(["test", "Nothing"]) == cli.MISUSE
    assert "Known: Shop" in capsys.readouterr().err
    assert cli.main(["test", "Shop", "--suite", "None"]) == cli.MISUSE
    assert cli.main(["projects"]) == cli.PASSED
    with pytest.raises(SystemExit) as stopped:
        cli.main(["test"])
    assert stopped.value.code == cli.MISUSE


def test_command_line_scan_and_timeouts(api, client, monkeypatch, tmp_path):
    setup(api)
    assert cli.main(["scan", "http://localhost:3001/", "--timeout", "0"]) == cli.NO_ANSWER
    assert api.get("/runs").json()[0]["status"] == "cancelled"
    ending(api, monkeypatch, [], findings=[FINDING])
    report = tmp_path / "r.xml"
    assert cli.main(["scan", "Shop", "--junit", str(report)]) == cli.FAILED
    assert 'failures="1"' in report.read_text(encoding="utf-8")
    monkeypatch.delenv("BUGPILOT_TOKEN", raising=False)
    with pytest.raises(Problem):
        Client()


def test_unreachable_service_is_not_a_test_failure(monkeypatch):
    monkeypatch.setenv("BUGPILOT_TOKEN", "t")
    monkeypatch.setenv("BUGPILOT_URL", "http://127.0.0.1:9")
    assert cli.main(["projects"]) == cli.NO_ANSWER


def test_github_gets_one_comment_and_no_mentions(receiver, monkeypatch, tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7, "head": {"sha": "abc"}}}))
    for name, value in {"GITHUB_TOKEN": "gh", "GITHUB_REPOSITORY": "o/r", "GITHUB_SHA": "merge",
                        "GITHUB_API_URL": receiver.url, "GITHUB_EVENT_PATH": str(event),
                        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md")}.items():
        monkeypatch.setenv(name, value)
    verdict = {"result": "failed", "reasons": ["1 failed: hello @team <img>"]}
    text = github.report("| @team |", verdict, "https://b.example/runs/1")
    assert "@team" not in text and "<img" not in text
    comments = "/repos/o/r/issues/7/comments"
    receiver.replies[("GET", comments)] = []
    assert github.publish(text, verdict, "https://b.example/runs/1", True) == []
    check = json.loads(receiver.got[0][3])
    assert (check["head_sha"], check["conclusion"]) == ("abc", "failure")
    assert [item[0] for item in receiver.got] == ["POST", "GET", "POST"]
    receiver.replies[("GET", comments)] = [{"id": 5, "body": text}]
    github.publish(text, verdict, "https://b.example/runs/1", True)
    assert receiver.got[-1][:2] == ("PATCH", "/repos/o/r/issues/comments/5")
    receiver.answers = [403, 403]
    assert len(github.publish(text, verdict, "x", True)) == 2
    assert github.annotations({"result": "failed", "reasons": ["a\nb"]}) == [
        "::error title=BugPilot::a%0Ab"]


async def test_agent_finds_fixes_and_verifies_over_mcp(api, client, monkeypatch):
    project, case = setup(api)
    run = api.post("/test-runs", json={"project_id": project}).json()["run_id"]
    end(api.store, run, [(case, "failed")], findings=[{**FINDING, "evidence": [
        {"check": "links", "rule": "broken-link", "target": "/x"}],
        "page_url": "http://localhost:3001/", "expected": "Works", "actual": "Does not"}])
    ending(api, monkeypatch, [])

    async with mcp.Client(build(client)) as agent:
        tools = {tool.name: tool for tool in (await agent.list_tools()).tools}
        assert tools["get_fix_context"].annotations.read_only_hint is True
        assert tools["run_tests"].annotations.read_only_hint is False

        async def use(name, **arguments):
            answer = await agent.call_tool(name, arguments)
            assert not answer.is_error, answer.content
            return (answer.structured_content or {}).get("result", answer.structured_content)

        found = await use("list_findings", project="Shop")
        context = await use("get_fix_context", finding_id=found[0]["id"])
        assert (context["expected"], context["status"]) == ("Works", "verified")
        result = await use("verify_finding", finding_id=found[0]["id"])
        assert result["gate"]["result"] == "passed"
        draft = await use("propose_test", project="Shop", title="New", spec=CHECK)
        assert draft["status"] == "draft"
        refused = await agent.call_tool("list_findings", {"project": "Other"})
        assert refused.is_error and "There is no project" in refused.content[0].text
