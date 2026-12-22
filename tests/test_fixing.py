"""Prompts for fixing findings, and the way of a finding from open to resolved."""
import pytest
from bugpilot_api import main
from bugpilot_core import finding_store, fix_prompt
from bugpilot_core.config import Settings
from bugpilot_core.database import (
    Base,
    Case,
    Execution,
    FindingRecord,
    Project,
    Run,
    SourceSnapshot,
    Store,
)
from bugpilot_core.security import hide_secrets
from bugpilot_core.workflow_store import record
from bugpilot_core.workflows import row, workflow
from conftest import add_operator
from fastapi.testclient import TestClient

SITE = "http://localhost:3001"


def defect(number: int, **more) -> dict:
    return {
        "id": f"defect-{number}", "title": f"Wrong input accepted. Age {number}",
        "status": "verified", "severity": "medium", "category": "form_validation",
        "expected": "The form refuses this value and says why", "actual": "The page reported success",
        "source": "max=99 on the field", "expectation_source": "observed_html_constraints",
        "page_url": f"{SITE}/people/new",
        "reproduction_steps": [f"Open {SITE}/people/new", "Type “100” into “Age”", "Press Save"],
        "verification": {"attempts": 2, "reproductions": 2},
        "regression_steps": [{"action": "fill", "label": "Age", "value": "100"}],
        "evidence": [{"dataset_id": "f0-1", "screenshot": "f0-1.png",
                      "writes": ["POST 201 /api/people"],
                      "page_errors": ["boom with token=abc12345"]}], **more}


@pytest.fixture
def client(database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins=SITE))
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: None)
    with store.session.begin() as session:
        session.add(Project(id="p", name="People", url=SITE))
        session.flush()
        session.add(Run(id="r", project_id="p", status="completed", request={}))
        session.add(SourceSnapshot(project_id="p", name="people.zip", analysis={"routes": [
            {"kind": "endpoint", "method": "POST", "path": "/api/people", "file": "api/people.py",
             "line": 12},
            {"kind": "endpoint", "method": "GET", "path": "/api/teams", "file": "api/teams.py",
             "line": 3}]}))
        session.flush()
        finding_store.observe(session, "p", "r", defect(1))
        finding_store.observe(session, "p", "r", defect(2))
        finding_store.observe(session, "p", "r", defect(
            3, status="needs_review", expectation_source="saved_record_is_kept"), "heuristic")
    with TestClient(main.app) as made:
        made.headers["Authorization"] = "Bearer " + "x" * 32
        yield made


def ids(client) -> dict[str, str]:
    return {item["fingerprint"]: item["id"] for item in client.get("/findings").json()}


def draft(client, *findings: str, mode: str = "detailed") -> dict:
    return client.get("/fix-prompts/draft", params={"finding_id": findings, "mode": mode}).json()


def test_a_prompt_names_only_what_is_known(client):
    found = draft(client, ids(client)["defect-1"])
    text = found["text"]
    assert found["mode"] == "detailed"
    for part in ("Investigate and fix this BugPilot finding", "3. Press Save", "Rule: max=99 on the field",
                 "2 of 2 repeat checks", "Screenshot: f0-1.png", "POST /api/people (201)",
                 "api/people.py:12 declares POST /api/people", "Application version: unknown",
                 "Hypothesis, not confirmed", "Do not weaken"):
        assert part in text, part
    assert "teams.py" not in text and "abc12345" not in text
    short = draft(client, ids(client)["defect-1"], mode="concise")["text"]
    assert len(short) < len(text) and "3. Press Save" in short


def test_an_uncertain_finding_is_only_investigated(client):
    known = ids(client)
    found = draft(client, known["defect-3"])
    assert found["mode"] == "investigation"
    assert "Do not change application code yet" in found["text"]
    assert "No approved requirement says so" in found["text"]
    # One uncertain finding makes the combined prompt careful as well.
    both = draft(client, known["defect-1"], known["defect-3"])
    assert both["mode"] == "investigation" and "Finding 2 of 2" in both["text"]


def test_each_change_is_a_version_and_the_same_text_is_not(client):
    known = ids(client)
    one, two = known["defect-1"], known["defect-2"]

    def save(**body):
        answer = client.post("/fix-prompts", json=body)
        assert answer.status_code == 201, answer.text
        return answer.json()

    first = save(finding_ids=[one])
    assert (first["version"], first["origin"]) == (1, "generated")
    assert save(finding_ids=[one])["id"] == first["id"]
    edited = save(finding_ids=[one], text="Only change the server. password=hunter2")
    assert (edited["version"], edited["origin"]) == (2, "edited")
    assert edited["text"] == "Only change the server. password=[REDACTED]"
    # The set of findings counts, not the order in which they were chosen.
    assert save(finding_ids=[two, one])["version"] == 1
    assert save(finding_ids=[one, two], text="Both")["version"] == 2
    listed = client.get("/fix-prompts", params={"finding_id": [one]}).json()
    assert [item["version"] for item in listed] == [2, 1]
    assert client.post("/fix-prompts", json={"finding_ids": ["missing"]}).status_code == 404


def test_only_a_passing_test_resolves_a_finding_that_can_be_repeated(client):
    finding = ids(client)["defect-1"]
    path = f"/findings/{finding}"
    assert client.get(path).json()["stage"] == "open"
    assert client.patch(path, json={"assignee": "nobody we know"}).status_code == 422
    assert client.patch(path, json={"assignee": "Olivia"}).json()["stage"] == "assigned"
    assert client.patch(path, json={"stage": "in_progress"}).json()["stage"] == "in_progress"
    refused = client.patch(path, json={"status": "resolved"})
    assert refused.status_code == 409 and "its test passes" in refused.json()["detail"]
    changed = client.patch(path, json={"stage": "fix_submitted"}).json()
    assert (changed["stage"], changed["status"]) == ("fix_submitted", "verified")
    commented = client.post(f"{path}/comments", json={"text": "Changed api/people.py"}).json()
    assert [(item["kind"], item["note"]) for item in commented["history"]][0] == (
        "comment", "Changed api/people.py")
    run_id = client.post(f"{path}/verify", json={"allow_writes": True}).json()["run_id"]
    checked = client.get(path).json()
    assert (checked["stage"], checked["verify_run_id"]) == ("verification_pending", run_id)
    # A check that never ended says nothing about the fix.
    client.post(f"/runs/{run_id}/cancel")
    assert client.get(path).json()["stage"] == "fix_submitted"
    closed = client.patch(path, json={"status": "false_positive"}).json()
    assert closed["stage"] == "closed"
    assert client.patch(path, json={"stage": "in_progress"}).status_code == 409


def test_related_findings_share_the_page(client):
    known = ids(client)
    related = client.get(f"/findings/{known['defect-1']}/related").json()
    assert {item["fingerprint"] for item in related} == {"defect-2", "defect-3"}


def test_a_finding_that_comes_back_starts_again(client):
    with main.store.session.begin() as session:
        record = session.query(FindingRecord).filter_by(fingerprint="defect-1").one()
        record.stage = "fix_submitted"
        finding_store.set_status(session, record, "resolved", "bugpilot", "Test passed")
        session.add(Run(id="later", project_id="p", status="completed", request={}))
        session.flush()
        finding_store.observe(session, "p", "later", defect(1))
        assert (record.status, record.stage) == ("reopened", "open")


@pytest.mark.parametrize(("text", "shown"), [
    ("Password: Password is required", "Password: Password is required"),
    ("password=hunter2&next=/", "password=[REDACTED]&next=/"),
    ("api_key: a1b2c3d4", "api_key: [REDACTED]"),
    ("Authorization: Bearer abcdefgh12345678", "Authorization: Bearer [REDACTED]"),
    ("http://me:secret@host/a", "http://[REDACTED]@host/a"),
    ("used ghp_abcdefghijklmnopqrstuvwx here", "used [REDACTED] here"),
])
def test_secrets_are_hidden_and_sentences_are_not(text, shown):
    assert hide_secrets(text) == shown


def test_versions_are_grouped_whatever_the_order():
    assert fix_prompt.group_of(["a", "b"]) == fix_prompt.group_of(["b", "a", "a"])
    assert fix_prompt.group_of(["a"]) != fix_prompt.group_of(["a", "b"])


def test_findings_are_stored_with_the_report_of_their_workflow(client):
    """Other people can work on a finding while the run still goes on."""
    item = {"id": "w1", "position": 1, "kind": "form", "name": "Create person", "status": "completed",
            "page_url": SITE, "findings": ["defect-9"]}
    payload = {"workflow": item, "cases": [], "findings": [defect(9)]}
    record(main.store, "r", "workflow_report", payload)
    found = client.get("/findings", params={"fingerprint": "defect-9"}).json()
    assert [(one["title"], one["occurrences"]) for one in found] == [(defect(9)["title"], 1)]
    assert "findings" not in main.store.events("r")[-1]["payload"]
    with main.store.session.begin() as session:
        run = session.get_one(Run, "r")
        finding_store.record_report(session, run, {"findings": [defect(9)]})
    assert client.get(f"/findings/{found[0]['id']}").json()["occurrences"] == 1


def test_failing_tests_have_a_prompt(client):
    """For one test or for all of a run. A test that is wrong is not a defect of the application."""
    flow = workflow(1, "form", "Create person", f"{SITE}/people/new", "Seen on the page")
    base = {"values": {"Age": "100", "Password": "password=hunter2"}, "action": "Send “Save”",
            "preconditions": f"Open {SITE}/people/new", "oracle": "max=99 on the field"}
    cases = [
        row(flow, "a", "Age above the limit", "boundary", **base, status="failed",
            expected="The form refuses this value", actual="Taken", findings=["defect-1"]),
        row(flow, "b", "Normal person", "positive", **base, status="inconclusive", actual="Unclear"),
        row(flow, "c", "Age at the limit", "boundary", **base, status="passed")]
    record(main.store, "r", "workflow_report",
           {"workflow": {**flow, "status": "partial"}, "cases": cases, "findings": []})
    with main.store.session.begin() as session:
        session.add(Case(id="case", project_id="p", title="People can be saved", kind="api", spec={},
                         risk="read_only"))
        session.flush()
        session.add(Execution(run_id="r", case_id="case", case_version=2, status="failed", detail={
            "reason": "Step 1 failed", "steps": [{
                "name": "GET /api/people", "status": "failed",
                "checks": [{"name": "Status is", "passed": False, "expected": 200, "actual": 500}],
                "request": {"method": "GET", "url": "/api/people"}, "response": {"status": 500}}]}))

    everything = client.get("/runs/r/test-prompt").json()
    text = everything["text"]
    assert (everything["tests"], everything["left_out"]) == (3, 0)
    assert text.index("Age above the limit") < text.index("Normal person")  # Failed ones first.
    assert "Age at the limit" not in text and "hunter2" not in text
    assert "Enter “100” into “Age”" in text and "max=99 on the field" in text
    assert "Status is 200, got 500" in text and "GET /api/people (500)" in text

    one = client.get("/runs/r/test-prompt", params={"test_id": f"{flow['id']}:a"}).json()
    assert one["tests"] == 1 and "Fix the application." in one["text"]
    unclear = client.get("/runs/r/test-prompt", params={"test_id": f"{flow['id']}:b"}).json()["text"]
    assert "Find out why there was no answer" in unclear
    assert client.get("/runs/r/test-prompt", params={"test_id": f"{flow['id']}:c"}).status_code == 404
    assert client.get("/runs/r/test-prompt", params={"workflow": flow["id"]}).json()["tests"] == 2
    assert client.get("/runs/unknown/test-prompt").status_code == 404
