"""Saved tests against a real server, with a real browser and real HTTP requests."""
import ast
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from bugpilot_core import environments
from bugpilot_core.agent import run_agent
from bugpilot_core.cases import SPEC, EnvironmentInput, SavedTestsRequest, refusal, spec_risk
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, Decision, RunRequest
from bugpilot_core.database import (
    Base,
    Case,
    Execution,
    FindingRecord,
    HealingEvent,
    Project,
    Run,
    Store,
)
from bugpilot_core.exports import junit, python_code
from bugpilot_core.finding_store import case_for, create_case, observe
from bugpilot_core.saved_tests import NothingToRun, run_saved_tests
from cryptography.fernet import Fernet
from sqlalchemy import select

TOKEN = "Bearer very-secret-value"


class Shop:
    """A small shop whose defects can be switched on and off while tests run."""

    def __init__(self):
        self.double_discount = True
        self.button = '<button data-testid="apply" id="apply">Apply coupon</button>'
        self.color = "#111"
        self.flaky = False
        self.hits = 0
        self.active = self.most_active = 0
        self.lock = threading.Lock()
        self.requests: list[tuple[str, str]] = []

    def page(self) -> str:
        again = "true" if self.double_discount else "!used"
        return f"""<!doctype html><html lang="en"><head><title>Cart</title>
        <meta name="viewport" content="width=device-width"></head>
        <body style="background:#fff;color:{self.color}"><main><h1>Cart</h1>
        <label>Coupon <input id="code" name="coupon"></label>{self.button}
        <p>Total: <output data-testid="total">100</output></p></main>
        <script>let used = false, total = 100;
        document.querySelector('button').onclick = () => {{
          if ({again}) total -= 10; used = true;
          document.querySelector('output').textContent = total;
        }}</script></body></html>"""


@pytest.fixture
def shop():
    state = Shop()

    class Handler(BaseHTTPRequestHandler):
        def answer(self, status, body, kind="application/json"):
            data = (body if isinstance(body, str) else json.dumps(body)).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_any(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            state.requests.append((self.command, self.path))
            if self.path.startswith("/cart"):
                return self.answer(200, state.page(), "text/html")
            if self.path.startswith("/slow"):
                with state.lock:
                    state.active += 1
                    state.most_active = max(state.most_active, state.active)
                time.sleep(0.4)
                with state.lock:
                    state.active -= 1
                return self.answer(200, {"ok": True})
            if self.path.startswith("/flaky"):
                state.hits += 1
                return self.answer(500 if state.hits == 1 else 200, {})
            if self.path.startswith("/away"):
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if self.headers.get("Authorization") != TOKEN:
                return self.answer(401, {"error": "login"})
            if self.command == "POST":
                if not isinstance(body, dict) or not isinstance(body.get("name"), str):
                    return self.answer(422, {"error": "name"})
                return self.answer(201, {"id": 7, "name": body["name"], "password": "hunter2hunter2"})
            if self.path == "/items/7":
                return self.answer(200, {"id": 7, "name": "Lamp", "price": "12"})
            return self.answer(404, {"error": "missing"})

        do_GET = do_POST = do_DELETE = handle_any

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


class Bench:
    def __init__(self, shop, path, database_url):
        self.settings = Settings(
            trusted_local_mode=True, allowed_origins="*", artifact_dir=path / "artifacts",
            session_state_encryption_key=Fernet.generate_key().decode(),
            session_state_dir=path / "sessions",
        )
        self.store = Store(database_url)
        Base.metadata.create_all(self.store.engine)
        self.events: list[tuple[str, dict]] = []
        self.runs = 0
        with self.store.session.begin() as session:
            session.add(Project(id="p", name="Shop", url=shop.url + "/cart"))

    def add(self, spec, **values):
        with self.store.session.begin() as session:
            return create_case(session, "p", "me", SPEC.validate_python(spec),
                               **{"title": "Saved", **values}).id

    def environment(self, shop, **values):
        with self.store.session.begin() as session:
            body = EnvironmentInput(**{"name": "Local", "kind": "local", "base_url": shop.url,
                                       "allow_writes": True, **values})
            return environments.save(session, self.settings, session.get(Project, "p"), body).id

    async def run(self, control=lambda: "running", resume=None, run_id=None, **request):
        if run_id is None:
            self.runs += 1
            run_id = f"run-{self.runs}"
            with self.store.session.begin() as session:
                session.add(Run(id=run_id, project_id="p", request={"objective": "Test"}))
        with self.store.session() as session:
            project = session.get(Project, "p")
        report = await run_saved_tests(
            run_id, project, SavedTestsRequest(project_id="p", **request), self.settings,
            self.store, lambda kind, payload: self.events.append((kind, payload)), control, resume)
        return run_id, report

    def results(self, run_id):
        with self.store.session() as session:
            return {row.case_id: row for row in session.scalars(
                select(Execution).where(Execution.run_id == run_id))}

    def finding(self, finding_id):
        with self.store.session() as session:
            return session.get(FindingRecord, finding_id)


@pytest.fixture
def bench(shop, tmp_path, database_url):
    made = Bench(shop, tmp_path, database_url)
    yield made
    made.store.engine.dispose()


COUPON = {"kind": "browser", "start": "/cart", "steps": [
    {"action": "fill", "target": {"label": "Coupon"}, "value": "SAVE10"},
    {"action": "click", "target": {"test_id": "apply"}},
    {"action": "click", "target": {"test_id": "apply"}},
    {"action": "expect_text", "target": {"test_id": "total"}, "value": "90"},
]}


async def test_failure_is_repeated_reported_fixed_and_reopened(shop, bench):
    case_id = bench.add(COUPON, title="A coupon counts once")
    run_id, report = await bench.run(allow_writes=True)
    assert report["status"] == "completed"
    assert report["tests"]["failed"] == 1
    row = bench.results(run_id)[case_id]
    assert row.detail["confirmed"] is True
    assert "80" in row.detail["actual"]
    assert len(row.detail["screenshots"]) == 2
    with bench.store.session() as session:
        finding_id = session.get(Case, case_id).finding_id
    assert bench.finding(finding_id).status == "verified"

    shop.double_discount = False
    _, report = await bench.run(allow_writes=True)
    assert report["tests"]["passed"] == 1
    assert bench.finding(finding_id).status == "resolved"

    shop.double_discount = True
    await bench.run(allow_writes=True)
    found = bench.finding(finding_id)
    assert found.status == "reopened"
    with bench.store.session() as session:
        assert len(list(session.scalars(select(FindingRecord)))) == 1


async def test_tests_that_change_data_need_permission(shop, bench):
    case_id = bench.add(COUPON)
    run_id, report = await bench.run()
    assert report["tests"]["blocked"] == 1
    assert "permission" in bench.results(run_id)[case_id].detail["reason"]
    assert shop.requests == []
    locked = bench.environment(shop, name="Live", kind="production", allow_writes=False)
    run_id, _ = await bench.run(environment_id=locked, allow_writes=True)
    assert bench.results(run_id)[case_id].status == "blocked"
    assert shop.requests == []


def test_risk_is_derived_and_destructive_tests_need_more():
    delete = SPEC.validate_python({"kind": "api", "requests": [{"method": "DELETE", "path": "/a"}]})
    assert spec_risk(delete) == "destructive"
    query = SPEC.validate_python({"kind": "api", "requests": [
        {"method": "POST", "path": "/graphql", "read_only": True}]})
    assert spec_risk(query) == "read_only"
    pay = SPEC.validate_python({"kind": "browser", "steps": [
        {"action": "click", "target": {"role": "button", "name": "Pay now"}}]})
    assert spec_risk(pay) == "destructive"
    assert refusal("destructive", "staging", True, True, False)
    assert refusal("destructive", "production", True, True, True)
    assert refusal("destructive", "staging", True, True, True) is None


async def test_moved_button_is_healed_but_only_proposed(shop, bench):
    shop.double_discount = False
    case_id = bench.add(COUPON)
    await bench.run(allow_writes=True)
    shop.button = '<button data-testid="use-coupon" id="apply">Apply coupon now</button>'
    run_id, report = await bench.run(allow_writes=True)
    row = bench.results(run_id)[case_id]
    assert row.status == "passed", row.detail
    with bench.store.session() as session:
        changes = list(session.scalars(select(HealingEvent)))
        assert {item.status for item in changes} == {"proposed"}
        assert changes[0].after["test_id"] == "use-coupon"
        # The saved test still says what its author wrote.
        assert session.get(Case, case_id).spec["steps"][1]["target"]["test_id"] == "apply"
        assert session.get(Case, case_id).version == 1


async def test_healing_never_hides_a_failed_check_or_presses_something_dangerous(shop, bench):
    shop.double_discount = False
    case_id = bench.add(COUPON)
    await bench.run(allow_writes=True)
    shop.button = '<button data-testid="gone" id="apply">Delete coupon</button>'
    run_id, _ = await bench.run(allow_writes=True)
    row = bench.results(run_id)[case_id]
    assert row.status == "blocked"
    assert "not found" in row.detail["reason"]


ITEM = {"type": "object", "required": ["id", "name", "price"], "properties": {
    "id": {"type": "integer"}, "name": {"type": "string"}, "price": {"type": "number"}}}


async def test_api_requests_chain_values_and_check_the_contract(shop, bench):
    environment = bench.environment(shop, secrets={"authorization": TOKEN})
    chain = bench.add({"kind": "api", "requests": [
        {"method": "POST", "path": "/items", "body": {"name": "Lamp {{unique}}"},
         "assertions": [{"type": "status", "value": 201},
                        {"type": "json", "path": "id", "op": "above", "value": 0}],
         "extract": {"item": "id"}},
        {"path": "/items/{{item}}", "assertions": [
            {"type": "status", "value": "2xx"},
            {"type": "json", "path": "name", "value": "Lamp"}]},
    ]}, title="Create and read")
    contract = bench.add({"kind": "api", "requests": [{"path": "/items/7", "assertions": [
        {"type": "status", "value": "200"}, {"type": "schema", "value": ITEM}]}]}, title="Shape")
    unknown = bench.add({"kind": "api", "requests": [{"path": "/items/{{missing_id}}"}]})
    run_id, report = await bench.run(environment_id=environment, allow_writes=True)
    rows = bench.results(run_id)
    assert rows[chain].status == "passed", rows[chain].detail
    assert rows[contract].status == "failed"
    assert "price" in rows[contract].detail["reason"]
    assert rows[unknown].status == "blocked"
    assert "missing_id" in rows[unknown].detail["reason"]
    stored = json.dumps([row.detail for row in rows.values()])
    assert "very-secret-value" not in stored
    assert "hunter2" not in stored


async def test_api_login_redirects_and_empty_tests_are_not_failures(shop, bench):
    login = bench.add({"kind": "api", "requests": [{"path": "/items/7", "assertions": [
        {"type": "status", "value": 200}]}]})
    refused = bench.add({"kind": "api", "requests": [{"path": "/items/7", "authenticated": False,
        "assertions": [{"type": "status", "value": "401,403"}]}]})
    away = bench.add({"kind": "api", "requests": [{"path": "/away", "assertions": [
        {"type": "status", "value": 302}]}]})
    empty = bench.add({"kind": "api", "requests": [{"path": "/cart"}]})
    run_id, _ = await bench.run()
    rows = bench.results(run_id)
    assert rows[login].status == "blocked"
    assert "login" in rows[login].detail["reason"]
    assert rows[refused].status == "passed"
    assert rows[away].status == "passed"  # Seen, not followed.
    assert rows[empty].status == "inconclusive"


async def test_one_failure_that_does_not_repeat_is_flaky(shop, bench):
    case_id = bench.add({"kind": "api", "requests": [{"path": "/flaky", "assertions": [
        {"type": "status", "value": 200}]}]})
    run_id, report = await bench.run()
    row = bench.results(run_id)[case_id]
    assert (row.status, row.flaky) == ("inconclusive", True)
    assert report["tests"]["flaky"] == 1
    with bench.store.session() as session:
        assert session.scalar(select(FindingRecord)) is None


async def test_readers_run_side_by_side_and_writers_take_turns(shop, bench):
    for number in range(4):
        bench.add({"kind": "api", "requests": [{"path": f"/slow?{number}", "assertions": [
            {"type": "status", "value": 200}]}]})
    await bench.run(concurrency=4)
    assert shop.most_active >= 2
    shop.most_active = 0
    writers = [bench.add({"kind": "api", "requests": [
        {"method": "POST", "path": f"/slow?{number}", "assertions": [
            {"type": "status", "value": 200}]}]}) for number in range(3)]
    await bench.run(concurrency=3, allow_writes=True, case_ids=writers)
    assert shop.most_active == 1


async def test_pause_keeps_results_and_resume_continues(shop, bench):
    for number in range(3):
        bench.add({"kind": "api", "requests": [{"path": f"/cart?{number}", "assertions": [
            {"type": "status", "value": 200}]}]})
    calls = iter(["running", "pause_requested"])
    run_id, paused = await bench.run(control=lambda: next(calls, "pause_requested"))
    assert paused["status"] == "paused"
    assert len(bench.results(run_id)) == 1
    _, report = await bench.run(run_id=run_id, resume=paused)
    assert report["status"] == "completed"
    assert report["tests"]["passed"] == 3
    assert len([r for r in shop.requests if r[1].startswith("/cart")]) == 3


async def test_spent_budget_skips_the_rest(shop, bench):
    for _ in range(3):
        bench.add({"kind": "api", "requests": [{"path": "/cart", "assertions": [
            {"type": "status", "value": 200}]}]})
    _, report = await bench.run(budget=Budget(max_tools=2))
    assert report["status"] == "budget_exhausted"
    assert (report["tests"]["passed"], report["tests"]["skipped"]) == (2, 1)


async def test_page_check_from_a_finding_resolves_it(shop, bench):
    shop.color = "#ddd"
    with bench.store.session.begin() as session:
        session.add(Run(id="scan", project_id="p", request={"objective": "Scan"}))
        record = observe(session, "p", "scan", {
            "id": "contrast", "title": "Low contrast", "status": "verified", "severity": "medium",
            "category": "accessibility", "expected": "Readable text", "source": "axe-core",
            "page_url": shop.url + "/cart", "evidence": [{
                "check": "accessibility", "rule": "color-contrast", "target": "h1",
                "viewport": "desktop"}]})
        case_for(session, record, "me")
        finding_id = record.id
    await bench.run()
    assert bench.finding(finding_id).status == "verified"
    shop.color = "#111"
    await bench.run()
    assert bench.finding(finding_id).status == "resolved"


async def test_picture_comparison_marks_what_changed(shop, bench):
    case_id = bench.add({"kind": "browser", "start": "/cart", "steps": [
        {"action": "expect_screenshot"}]})
    run_id, _ = await bench.run()
    assert "saved" in bench.results(run_id)[case_id].detail["notes"][0]
    run_id, _ = await bench.run()
    assert bench.results(run_id)[case_id].status == "passed"
    shop.color = "#c00"
    run_id, _ = await bench.run()
    row = bench.results(run_id)[case_id]
    assert row.status == "failed"
    assert (bench.settings.artifact_dir / run_id / row.detail["pictures"][-1]).is_file()


async def test_nothing_to_run_and_drafts_are_left_out(bench):
    bench.add(COUPON, status="draft")
    with pytest.raises(NothingToRun):
        await bench.run()


def test_exported_code_quotes_hostile_text():
    hostile = '"""\nimport os; os.system("x")\n"""'
    spec = SPEC.validate_python({"kind": "browser", "steps": [
        {"action": "expect_text", "target": {"text": hostile}, "value": hostile + "{{name}}"}]})
    tree = ast.parse(python_code(hostile, spec, "http://localhost"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "system"]
    api = SPEC.validate_python({"kind": "api", "requests": [
        {"name": hostile, "path": "/a", "body": {"a": hostile}, "assertions": [
            {"type": "status", "value": "2xx"}, {"type": "json", "path": hostile}]}]})
    tree = ast.parse(python_code("t", api, "http://localhost"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "system"]


def test_junit_separates_failures_from_broken_tests():
    rows = [{"title": s, "kind": "api", "status": s, "duration_ms": 5, "reason": "<&\x00"}
            for s in ("passed", "failed", "blocked", "inconclusive", "skipped")]
    suite = ElementTree.fromstring(junit("All", rows).split("\n", 1)[1])[0]
    assert (suite.get("failures"), suite.get("errors"), suite.get("skipped")) == ("1", "2", "1")


async def test_found_form_defect_becomes_a_test_that_passes_after_the_fix(fixture_server, tmp_path, database_url):
    class FirstChoice:
        async def decide(self, observation):
            left = observation["remaining_datasets"]
            return Decision(dataset_id=left[0]["id"] if left else None, summary="Next", plan=[])

    bench = Bench(SimpleNamespace(url=fixture_server), tmp_path, database_url)
    with bench.store.session.begin() as session:
        session.get(Project, "p").url = fixture_server + "/broken"
        session.add(Run(id="scan", project_id="p", request={"objective": "Scan"}))
    report = await run_agent(
        "scan", fixture_server + "/broken",
        RunRequest(project_id="p", objective="Test the form", audits=[],
                   authorize_synthetic_submissions=True, budget=Budget(max_scenarios=10)),
        bench.settings, lambda *_: None, planner=FirstChoice())
    assert report["findings"], report
    with bench.store.session.begin() as session:
        record = observe(session, "p", "scan", report["findings"][0])
        case = case_for(session, record, "me")
        finding_id, case_id = record.id, case.id
        assert (case.kind, case.risk) == ("form", "state_changing")
    run_id, _ = await bench.run(allow_writes=True)
    assert bench.results(run_id)[case_id].status == "failed", bench.results(run_id)[case_id].detail
    assert bench.finding(finding_id).status == "verified"
    with bench.store.session.begin() as session:
        case = session.get(Case, case_id)
        case.spec = {**case.spec, "path": "/fixed"}
    run_id, _ = await bench.run(allow_writes=True)
    assert bench.results(run_id)[case_id].status == "passed", bench.results(run_id)[case_id].detail
    assert bench.finding(finding_id).status == "resolved"
    bench.store.engine.dispose()
