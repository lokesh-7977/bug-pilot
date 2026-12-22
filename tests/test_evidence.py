"""Evidence, speed, fixtures, logins, one-time codes and journeys against real local servers."""
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from bugpilot_core import environments
from bugpilot_core.audit import Auditor
from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.budget import Meter
from bugpilot_core.cases import SPEC, EnvironmentInput, Hooks, Mock, SavedTestsRequest, spec_risk
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, RunRequest
from bugpilot_core.database import Base, Case, Event, Execution, Project, Run, RunInput, Store, now
from bugpilot_core.exports import python_code
from bugpilot_core.finding_store import create_case
from bugpilot_core.inbox import CodeMissing, find_code, find_link, totp
from bugpilot_core.journeys import JourneyRequest, Move, run_journey
from bugpilot_core.model import Answer
from bugpilot_core.retention import purge_artifacts
from bugpilot_core.saved_tests import run_saved_tests
from bugpilot_core.sessions import list_storage_states, load_storage_state, state_cipher
from bugpilot_core.sign_in import HANDS, SignIn, forget, put
from conftest import add_operator
from cryptography.fernet import Fernet
from pydantic import ValidationError
from sqlalchemy import select

ADMIN, VIEWER = "admin-token-123456", "viewer-token-123456"


class Office:
    """A small application with logins, codes, orders and slow pages."""

    def __init__(self):
        self.requests: list[tuple[str, str, str, str]] = []
        self.orders: dict[str, str] = {}
        self.mail: list[dict] = []
        self.code = "482915"
        self.slow = 0.0
        self.leaked: list[str] = []
        self.elsewhere = 0
        self.other = ""


PAGE = """<!doctype html><html lang="en"><head><title>{title}</title>
<meta name="viewport" content="width=device-width"></head><body><main>{body}</main></body></html>"""
SIGN_IN = """<h1>Sign in</h1><form method="get" action="/account">
<label>Email <input name="email"></label><label>Password <input name="word"></label>
<button>Sign in</button></form>"""
# The sign-in page of another site, with a box to tick.
GATE = """<!doctype html><title>Company login</title><form action="URL/enter">
<input name="word" type="password" style="position:fixed;left:0;top:0;width:600px;height:100px">
<input type="checkbox" name="agree" required style="position:fixed;top:200px">
<button style="position:fixed;top:300px">Continue</button></form>"""
CODE_PAGE = """<h1>Enter code</h1><label>Email <input id="mail"></label>
<button onclick="fetch('/send?to=' + encodeURIComponent(mail.value), {method: 'POST'})">Send code</button>
<label>Code <input id="code"></label><button onclick="check()">Verify</button><p role="status"></p>
<script>async function check() {
 const ok = await (await fetch('/verify?code=' + code.value)).json();
 document.querySelector('[role=status]').textContent = ok.valid ? 'Welcome back' : 'Wrong code';
}</script>"""
ORDERS = """<h1>Orders</h1><p id="state">Loading</p><script>
fetch('/api/orders').then(r => r.ok ? r.json() : Promise.reject()).then(
 list => { state.textContent = list.length + ' orders'; }).catch(
 () => { state.textContent = 'Orders are not available. Try again'; });
console.warn('Bearer abcdef123456 was used');</script>"""
FORM = """<h1>New ticket</h1><label>Topics <select id="topics" multiple>
<option>Billing</option><option>Login</option><option>Other</option></select></label>
<label>City <input id="city" role="combobox" oninput="show()"></label><ul id="list"></ul>
<label>File <input type="file" id="file" style="display:none"></label>
<div id="note" contenteditable="true" role="textbox" aria-label="Note"></div>
<button onclick="done()">Create</button><p role="status"></p><script>
function show() { list.innerHTML = '<li role="option">Berlin</li>';
 list.firstChild.onclick = () => { city.value = 'Berlin'; list.innerHTML = ''; }; }
function done() { document.querySelector('[role=status]').textContent =
 Array.from(topics.selectedOptions).map(o => o.value).join('+') + ' ' + city.value + ' '
 + file.files.length + ' ' + note.textContent; }</script>"""


@pytest.fixture
def office():
    state = Office()

    class Other(BaseHTTPRequestHandler):
        def do_GET(self):
            state.elsewhere += 1
            state.leaked += [value for value in self.headers.values() if ADMIN in value]
            body = b"{}"
            if self.path == "/signin":
                body = GATE.replace("URL", state.url).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    class Handler(BaseHTTPRequestHandler):
        def answer(self, status, body, **headers):
            html = isinstance(body, str)
            data = (body if html else json.dumps(body)).encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html" if html else "application/json")
            self.send_header("Content-Length", str(len(data)))
            for name, value in headers.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(data)

        def page(self, title, body):
            self.answer(200, PAGE.format(title=title, body=body))

        def handle_any(self):
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            token = self.headers.get("Authorization") or ""
            cookie = self.headers.get("Cookie") or ""
            state.requests.append((self.command, url.path, token,
                                   self.headers.get("X-Api-Key") or ""))
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            if url.path == "/api/v1/search":
                return self.answer(200, {"messages": state.mail})
            if url.path.startswith("/api/v1/message/"):
                found = next(m for m in state.mail if m["ID"] == url.path.rsplit("/", 1)[1])
                return self.answer(200, found)
            if url.path == "/send":
                state.mail.append({
                    "ID": str(len(state.mail)), "Created": datetime.now(UTC).isoformat(),
                    "To": [{"Address": query["to"]}], "Subject": "Your code",
                    "Text": f"Your code is {state.code}. It works for 10 minutes. © 2026",
                    "HTML": f'<a href="http://evil.example/x">no</a>'
                            f'<a href="{state.url}/confirm?token=abc">Confirm</a>'})
                return self.answer(200, {})
            if url.path == "/verify":
                return self.answer(200, {"valid": query.get("code") in {
                    state.code, totp("JBSWY3DPEHPK3PXP")}})
            if url.path == "/confirm":
                return self.page("Confirmed", "<h1>Address confirmed</h1>")
            if url.path == "/account":
                if query.get("word") == "correct-horse":
                    return self.answer(200, PAGE.format(title="Account", body="<h1>Your account</h1>"),
                                       Set_Cookie="login=yes; Path=/")
                if "login=yes" in cookie:
                    return self.page("Account", "<h1>Your account</h1>")
                return self.page("Sign in", SIGN_IN)
            if url.path == "/app":
                if "login=yes" in cookie:
                    return self.page("Staff", "<h1>Staff area</h1>")
                return self.answer(302, {}, Location=state.other + "/signin")
            if url.path == "/enter":
                right = query.get("word") == "correct-horse" and "agree" in query
                return self.answer(302, {}, Location="/app",
                                   **({"Set_Cookie": "login=yes; Path=/"} if right else {}))
            if url.path == "/who":
                name = "admin" if ADMIN in token else "viewer" if VIEWER in token else "nobody"
                return self.page("Who", f"<h1>Hello {name}</h1>")
            if url.path == "/away":
                return self.page("Away", f"<h1>Away</h1><script>fetch('{state.url}/jump')</script>")
            if url.path == "/moved":
                return self.answer(302, {}, Location="/who")
            if url.path == "/jump":
                return self.answer(302, {}, Location=state.other + "/elsewhere",
                                   Access_Control_Allow_Origin="*")
            if url.path == "/orders":
                return self.page("Orders", ORDERS)
            if url.path == "/code":
                return self.page("Code", CODE_PAGE)
            if url.path == "/form":
                return self.page("Form", FORM)
            if url.path == "/late":
                return self.page("Late", "<div id='a'></div><script>setTimeout(() => { a.innerHTML = "
                                 "'<h1>Dashboard</h1><button>Reload</button>' }, 4500);"
                                 "fetch('/wait')</script>")
            if url.path == "/wait":
                time.sleep(5)
                return self.answer(200, {})
            if url.path == "/empty":
                return self.page("Empty", "<div></div>")
            if url.path == "/slow":
                time.sleep(state.slow)
                return self.page("Slow", "<h1>Slow page</h1>")
            if url.path == "/jumpy":
                return self.page("Jumpy", "<div id='a'></div><p style='height:500px'>Text</p><script>"
                                 "setTimeout(() => { a.style.height = '600px'; }, 600)</script>")
            if url.path == "/api/orders" and self.command == "GET":
                return self.answer(200, list(state.orders.values()))
            if url.path == "/api/orders":
                if ADMIN not in token:
                    return self.answer(403, {"error": "role"})
                number = str(len(state.requests))
                state.orders[number] = body["name"]
                return self.answer(201, {"id": number, "access_token": f"made-{number}-secret"})
            if url.path.startswith("/api/orders/"):
                key = url.path.rsplit("/", 1)[1]
                if self.command == "DELETE":
                    state.orders.pop(key, None)
                    return self.answer(204, {})
                if key in state.orders:
                    return self.answer(200, {"name": state.orders[key]})
                return self.answer(404, {"error": "missing"})
            return self.page("Home", '<h1>Home</h1><a href="/orders">Orders</a> '
                                     '<a href="/form">New ticket</a> <button>Delete all</button>')

        do_GET = do_POST = do_DELETE = handle_any

        def log_message(self, *_):
            pass

    servers = []
    for handler in (Handler, Other):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    state.url = f"http://127.0.0.1:{servers[0].server_port}"
    state.other = f"http://127.0.0.1:{servers[1].server_port}"
    yield state
    for server in servers:
        server.shutdown()
        server.server_close()


class Bench:
    def __init__(self, office, path, database_url):
        self.office = office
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
            session.add(Project(id="p", name="Office", url=office.url))

    def add(self, spec, **values):
        with self.store.session.begin() as session:
            return create_case(session, "p", "test", SPEC.validate_python(spec),
                               **{"title": "A test", **values}).id

    def environment(self, **values):
        with self.store.session.begin() as session:
            return environments.save(session, self.settings, session.get(Project, "p"),
                                     EnvironmentInput(**{
                                         "name": "Local", "base_url": self.office.url,
                                         "allow_writes": True, **values})).id

    async def run(self, control=lambda: "running", budget=None, **request):
        self.runs += 1
        run_id = f"run-{self.runs}"
        with self.store.session.begin() as session:
            session.add(Run(id=run_id, project_id="p", status="running", request={}))
        with self.store.session() as session:
            project = session.get(Project, "p")
        report = await run_saved_tests(
            run_id, project, SavedTestsRequest(
                project_id="p", budget=budget or Budget(max_tools=300, max_seconds=90), **request),
            self.settings, self.store, lambda kind, body: self.events.append((kind, body)), control)
        with self.store.session() as session:
            rows = {row.case_id: row for row in session.scalars(
                select(Execution).where(Execution.run_id == run_id))}
        return run_id, report, rows

    def files(self, run_id):
        return {path.name: path for path in (self.settings.artifact_dir / run_id).iterdir()}


@pytest.fixture
def bench(office, tmp_path, database_url):
    made = Bench(office, tmp_path, database_url)
    yield made
    made.store.engine.dispose()


def see(text, css="h1"):
    return {"action": "expect_text", "target": {"css": css}, "value": text}


async def test_failure_keeps_video_log_and_marked_picture(bench):
    bad = bench.add({"kind": "browser", "start": "/orders", "steps": [see("Nothing")]})
    good = bench.add({"kind": "browser", "start": "/orders", "steps": [see("Orders")]})
    run_id, _, rows = await bench.run()
    files, detail = bench.files(run_id), rows[bad].detail
    for key in ("video", "log", "marked", "screenshot"):
        assert files[detail[key]].stat().st_size > 0, key
    log = json.loads(files[detail["log"]].read_text(encoding="utf-8"))
    request = next(item for item in log if item["kind"] == "request" and "/api/orders" in item["url"])
    assert request["status"] == 200 and request["method"] == "GET" and request["at_ms"] >= 0
    assert "abcdef123456" not in json.dumps(log)
    assert any(item["kind"] == "console" and item["level"] == "warning" for item in log)
    assert detail["steps"][0]["at_ms"] >= 0
    assert "video" not in rows[good].detail and "trace" not in rows[good].detail
    assert not [name for name in files if name.startswith("recording-")]

    run_id, _, rows = await bench.run(case_ids=[good], evidence="always")
    files = bench.files(run_id)
    assert files[rows[good].detail["video"]].suffix == ".webm"
    assert files[rows[good].detail["trace"]].suffix == ".zip"


async def test_slow_pages_are_waited_for_and_empty_ones_reported(bench, office, tmp_path):
    """Seen on a real site: a slow page was tested while it was still white."""
    meter = Meter(Budget(max_seconds=90))
    async with BrowserRuntime(bench.settings, office.url, meter, tmp_path / "x", live=True) as browser:
        await browser.goto(office.url + "/late")
        assert browser.page and "Dashboard" in await browser.page.inner_text("body")
        assert not await browser.shows_nothing()
        # People who watch the run see the page that is open now. Only for them it works slowly.
        assert not browser.watched()
        (tmp_path / "x" / "live.watched").touch()
        assert browser.watched()
        shown = tmp_path / "x" / "live.jpg"
        before = shown.read_bytes()
        assert before.startswith(b"\xff\xd8")
        await browser.goto(office.url + "/orders")
        await asyncio.sleep(1)
        assert shown.read_bytes() != before
        # They also see where it points and clicks, and the page knows nothing of it.
        await browser.page.evaluate("""document.body.innerHTML =
            '<h1>Orders</h1><button>Totals</button><label>Secret <input></label>'""")
        button = browser.page.get_by_role("button")
        await browser.point(button)
        await button.click()
        await browser.page.get_by_label("Secret").fill("hunter2")
        await asyncio.sleep(0.3)
        hands = json.loads((tmp_path / "x" / "live.json").read_text(encoding="utf-8"))
        assert {"click", "move"} <= {item["kind"] for item in hands if item["label"] == "Totals"}
        assert hands[-1]["kind"] == "type" and hands[-1]["label"] == "Secret"
        assert "hunter2" not in json.dumps(hands)
        assert all(0 <= item["x"] <= 1 and 0 <= item["y"] <= 1 for item in hands)
        assert await browser.page.evaluate("typeof window.bugpilotHand") == "undefined"
        await browser.goto(office.url + "/empty")
        assert await browser.shows_nothing()
        auditor = Auditor(browser, RunRequest(project_id="p", objective="Look at pages"),
                          lambda *_: None)
        found = await auditor.observe(office.url + "/empty", "desktop", {"runtime"}, "empty")
        assert [item.rule for item in found] == ["empty-page"]
    assert not shown.exists() and not shown.with_name("live.json").exists()


async def test_new_text_has_to_appear_after_the_action(bench, office, tmp_path):
    """Seen with a real model: a check for a word that is always on the page passed."""
    def spec(code, text):
        return {"kind": "browser", "start": "/code", "steps": [
            {"action": "fill", "target": {"css": "#code"}, "value": code},
            {"action": "click", "target": {"role": "button", "name": "Verify"}},
            {"action": "expect_new_text", "value": text}]}

    cases = {("482915", "welcome  BACK"): "passed", ("1", "code"): "passed",
             ("1", "Welcome back"): "failed", ("1", "Email"): "blocked"}
    ids = {key: bench.add(spec(*key)) for key in cases}
    _, _, rows = await bench.run(allow_writes=True)
    assert {key: rows[ids[key]].status for key in cases} == cases
    assert "before the last action" in rows[ids["1", "Email"]].detail["reason"]

    # The exported file decides the same. All at once, because the failing ones wait a long time.
    async def exported(number, key):
        file = tmp_path / f"exported_{number}.py"
        file.write_text(python_code("x", SPEC.validate_python(spec(*key)), office.url)
                        .replace("welcome  BACK", "welcome BACK") + "\n\ntest_saved_case()\n",
                        encoding="utf-8")
        return await asyncio.to_thread(subprocess.run, [sys.executable, str(file)],
                                       capture_output=True, text=True, timeout=90)

    done = await asyncio.gather(*(exported(number, key) for number, key in enumerate(cases)))
    for status, result in zip(cases.values(), done, strict=True):
        assert (result.returncode == 0) == (status == "passed"), result.stderr


async def test_fixtures_share_values_and_always_tidy_up(bench, office):
    where = bench.environment(
        secrets={"admin": ADMIN}, logins=[{"name": "Admin", "kind": "header", "secret": "admin",
                                           "prefix": "Bearer "}])
    create = bench.add({"kind": "api", "requests": [{
        "method": "POST", "path": "/api/orders", "login": "Admin", "body": {"name": "{{unique}}"},
        "assertions": [{"type": "status", "value": "201"}],
        "extract": {"order": "id", "key": "access_token"}}]}, title="Create an order")
    remove = bench.add({"kind": "api", "requests": [{
        "method": "DELETE", "path": "/api/orders/{{order}}", "login": "Admin",
        "assertions": [{"type": "status", "value": "204"}]}]}, title="Delete the order")
    read = bench.add({"kind": "api", "requests": [{
        "path": "/api/orders/{{order}}", "assertions": [
            {"type": "json", "path": "name", "value": "{{unique}} changed"}]}]},
        hooks=Hooks(setup=[create], cleanup=[remove]).model_dump())
    _, report, rows = await bench.run(
        case_ids=[read], environment_id=where, allow_writes=True, allow_destructive=True)
    row = rows[read]
    # Both attempts got their own order, and both orders are gone although the test failed.
    assert row.status == "failed" and row.detail["confirmed"]
    assert office.orders == {}
    assert [item["stage"] for item in report["fixtures"]] == ["setup", "cleanup"] * 2
    assert {item["status"] for item in report["fixtures"]} == {"passed"}

    # Without permission to delete, the leftover is reported and not hidden.
    _, report, rows = await bench.run(case_ids=[read], environment_id=where, allow_writes=True)
    assert any("Delete the order" in note for note in rows[read].detail["notes"])
    assert "may delete" in report["fixtures"][-1]["reason"]


async def test_setup_of_the_run_shares_results_and_blocks_when_it_fails(bench, office):
    create = bench.add({"kind": "api", "requests": [{
        "method": "POST", "path": "/api/orders", "headers": {"Authorization": f"Bearer {ADMIN}"},
        "body": {"name": "Lamp"}, "assertions": [{"type": "status", "value": "201"}],
        "extract": {"order": "id"}}]}, title="Create an order")
    remove = bench.add({"kind": "api", "requests": [{
        "method": "POST", "path": "/api/nothing",
        "assertions": [{"type": "status", "value": "200"}]}]}, title="Tidy up")
    read = bench.add({"kind": "api", "requests": [{
        "path": "/api/orders/{{order}}",
        "assertions": [{"type": "json", "path": "name", "value": "Lamp"}]}]})
    where = bench.environment(hooks={"setup": [create], "cleanup": [remove]})
    _, report, rows = await bench.run(case_ids=[read], environment_id=where, allow_writes=True)
    assert rows[read].status == "passed"
    assert [item["title"] for item in report["fixtures"]] == ["Create an order", "Tidy up"]
    # The allowance is used up, and cleanup runs anyway.
    _, report, _ = await bench.run(case_ids=[read], environment_id=where, allow_writes=True,
                                   budget=Budget(max_tools=1, max_seconds=90))
    assert report["status"] == "budget_exhausted"
    assert [item["status"] for item in report["fixtures"]] == ["passed", "passed"]
    _, report, rows = await bench.run(case_ids=[read], environment_id=where)
    assert rows[read].status == "blocked" and "Create an order" in rows[read].detail["reason"]


async def test_logins_act_as_different_people(bench, office):
    sign_in = bench.add({"kind": "browser", "start": "/account", "steps": [
        {"action": "fill", "target": {"label": "Email"}, "value": "{{email}}"},
        {"action": "fill", "target": {"label": "Password"}, "value": "{{password}}"},
        {"action": "click", "target": {"role": "button", "name": "Sign in"}},
        see("Your account")]}, title="Sign in")
    where = bench.environment(
        secrets={"admin": ADMIN, "viewer": VIEWER, "password": "correct-horse"},
        logins=[{"name": "Admin", "kind": "header", "secret": "admin", "prefix": "Bearer "},
                {"name": "Viewer", "kind": "header", "secret": "viewer", "prefix": "Bearer "},
                {"name": "Customer", "kind": "test", "case_id": sign_in}])

    def who(login, text, start="/who"):
        return bench.add({"kind": "browser", "start": start, "login": login, "steps": [see(text)]})

    cases = [who("Admin", "Hello admin"), who("Viewer", "Hello viewer"), who("", "Hello nobody"),
             who("Customer", "Your account", "/account"), who("", "Sign in", "/account")]
    missing = who("Boss", "Hello")
    refused = bench.add({"kind": "api", "requests": [{
        "method": "POST", "path": "/api/orders", "login": "Viewer", "body": {"name": "x"},
        "assertions": [{"type": "status", "value": "403"}]}]})
    run_id, report, rows = await bench.run(
        case_ids=[*cases, missing, refused], environment_id=where, allow_writes=True,
        evidence="always")
    assert [rows[case].status for case in [*cases, refused]] == ["passed"] * 6, [
        rows[case].detail.get("reason") for case in [*cases, refused]]
    assert rows[missing].status == "blocked" and "no login called Boss" in rows[missing].detail["reason"]
    assert [item["stage"] for item in report["fixtures"]] == ["login"]
    # Signing in is never traced, and no file holds a secret.
    assert "trace" not in rows[cases[0]].detail and "trace" in rows[cases[2]].detail
    for path in bench.files(run_id).values():
        data = path.read_bytes()
        assert ADMIN.encode() not in data and b"correct-horse" not in data, path.name


async def test_a_token_never_leaves_the_tested_site(bench, office):
    where = bench.environment(secrets={"admin": ADMIN}, logins=[
        {"name": "Admin", "kind": "header", "header": "X-Api-Key", "secret": "admin"}])
    case = bench.add({"kind": "browser", "start": "/away", "login": "Admin", "steps": [
        see("Away"), {"action": "open", "value": "/moved"}, see("Hello")]})
    _, _, rows = await bench.run(case_ids=[case], environment_id=where)
    assert rows[case].status == "passed", rows[case].detail
    assert office.elsewhere, "The redirect was not followed, so this proves nothing"
    assert office.leaked == []
    # The redirect inside the site still carries the login.
    assert [key for _, path, _, key in office.requests if path == "/who"] == [ADMIN]


async def test_code_from_mailbox_and_authenticator(bench, office):
    secret = "JBSWY3DPEHPK3PXP"
    where = bench.environment(inbox={"kind": "mailpit", "url": office.url, "timeout_seconds": 5},
                              secrets={"device": secret})
    # A message to somebody else, and an old one, must not be used.
    office.mail.append({"ID": "old", "To": [{"Address": "other@example.com"}], "Subject": "",
                        "Created": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
                        "Text": "Your code is 111111", "HTML": ""})
    send = [{"action": "fill", "target": {"label": "Email"}, "value": "{{email}}"},
            {"action": "click", "target": {"role": "button", "name": "Send code"}}]

    def enter(source):
        return [{"action": "code", "target": {"label": "Code"}, "value": source},
                {"action": "click", "target": {"role": "button", "name": "Verify"}},
                see("Welcome back", "[role=status]")]

    mailed = bench.add({"kind": "browser", "start": "/code", "steps": [*send, *enter("mailbox")]})
    office_page = bench.add({"kind": "browser", "start": "/code", "steps": enter("authenticator:device")})
    link = bench.add({"kind": "browser", "start": "/code", "steps": [
        *send, {"action": "open_link", "value": "/confirm"}, see("Address confirmed")]})
    run_id, _, rows = await bench.run(case_ids=[mailed, office_page, link], environment_id=where,
                                      allow_writes=True, evidence="always")
    assert [rows[case].status for case in (mailed, office_page, link)] == ["passed"] * 3, [
        row.detail.get("reason") for row in rows.values()]
    for row in rows.values():
        assert office.code not in json.dumps(row.detail) and "trace" not in row.detail
    for path in bench.files(run_id).values():
        assert office.code.encode() not in path.read_bytes(), path.name


async def test_person_enters_a_code(bench, office):
    case = bench.add({"kind": "browser", "start": "/code", "steps": [
        {"action": "code", "target": {"label": "Code"}, "value": "person: Code from your phone"},
        {"action": "click", "target": {"role": "button", "name": "Verify"}},
        see("Welcome back", "[role=status]")]})

    async def answer():
        while True:
            await asyncio.sleep(0.2)
            with bench.store.session.begin() as session:
                if row := session.scalar(select(RunInput).where(RunInput.status == "waiting")):
                    assert row.title == "Code from your phone"
                    row.value = state_cipher(bench.settings).encrypt(office.code.encode()).decode()
                    row.status = "given"
                    return

    helper = asyncio.create_task(answer())
    _, _, rows = await bench.run(case_ids=[case], allow_writes=True)
    helper.cancel()
    assert rows[case].status == "passed", rows[case].detail
    with bench.store.session() as session:
        row = session.scalar(select(RunInput))
        assert row.status == "used" and row.value is None
    assert office.code not in json.dumps(bench.events)


STAFF = "0b0c4a52-7a5c-4c0e-9a51-0d2f3c1b7e11"


async def sign_in(bench, path, *hands, reference=None):
    """Start the step that runs before a run, with a person who sends these hands."""
    bench.runs += 1
    run_id = f"sign-in-{bench.runs}"
    with bench.store.session.begin() as session:
        project = session.get(Project, STAFF) or Project(id=STAFF, name="Staff")
        project.url = bench.office.url + path
        session.add(project)
        session.flush()
        session.add(Run(id=run_id, project_id=STAFF, status="running", request={}))
        session.flush()
        session.expunge(project)
    step = SignIn(run_id, project, bench.settings, bench.store,
                  lambda kind, body: bench.events.append((kind, body)), lambda: "running")

    async def person():
        for group in hands:
            while not put(bench.store, bench.settings, run_id, HANDS.validate_python(group)):
                await asyncio.sleep(0.1)
            await asyncio.sleep(2)

    helper = asyncio.create_task(person())
    try:
        return run_id, await step.run(reference)
    finally:
        helper.cancel()


async def test_person_signs_in_before_the_run(bench, office):
    enter = [{"type": "click", "x": 0.1, "y": 0.05}, {"type": "text", "text": "correct-horse"},
             {"type": "key", "key": "Tab"}, {"type": "text", "text": " "},
             {"type": "key", "key": "Tab"}, {"type": "key", "key": "Enter"}]
    run_id, login = await sign_in(bench, "/app", [{"type": "done"}], enter, [{"type": "done"}])
    assert login
    kinds = [kind for kind, _ in bench.events]
    assert kinds == ["sign_in_needed", "sign_in_problem", "sign_in_done"]
    assert bench.events[0][1]["needed"] and bench.events[-1][1] == {"result": "signed_in"}
    state = load_storage_state(bench.settings, STAFF, login, office.url)
    assert [cookie["name"] for cookie in state["cookies"]] == ["login"]
    # The run's own browser is signed in, although it may not leave the site.
    async with BrowserRuntime(bench.settings, office.url + "/app", Meter(Budget()),
                              bench.settings.artifact_dir / "after", storage_state=state) as browser:
        assert "Staff area" in await browser.page.inner_text("body")
    with bench.store.session() as session:
        rows = list(session.scalars(select(RunInput)))
        assert [(row.title, row.status) for row in rows] == [("Sign in", "used")]
    assert "correct-horse" not in json.dumps(bench.events)

    # A login that still works is used without a question, and one for a single run is deleted.
    before = len(bench.events)
    assert (await sign_in(bench, "/app", reference=login))[1] == login
    assert len(bench.events) == before
    forget(bench.store, bench.settings, run_id, STAFF)
    forget(bench.store, bench.settings, run_id, STAFF)
    assert list_storage_states(bench.settings, STAFF) == []


async def test_sign_in_is_only_asked_for_when_needed(bench):
    assert (await sign_in(bench, "/orders"))[1] is None and bench.events == []
    assert (await sign_in(bench, "/account", [{"type": "skip"}]))[1] is None
    assert bench.events[-1] == ("sign_in_done", {"result": "skipped"})


async def test_simulated_answers_and_lost_session(bench):
    broken = bench.add({"kind": "browser", "start": "/", "steps": [
        {"action": "mock", "value": json.dumps({"url": "/api/orders", "status": 500})},
        {"action": "open", "value": "/orders"}, see("Orders are not available", "#state")]})
    offline = bench.add({"kind": "browser", "start": "/", "steps": [
        {"action": "mock", "value": json.dumps({"url": "/api/*", "fail": True})},
        {"action": "open", "value": "/orders"}, see("Orders are not available", "#state")]})
    expired = bench.add({"kind": "browser", "start": "/account?word=correct-horse", "steps": [
        {"action": "open", "value": "/account"}, see("Your account"),
        {"action": "forget_session"}, {"action": "open", "value": "/account"}, see("Sign in")]})
    _, _, rows = await bench.run()
    assert [rows[case].status for case in (broken, offline, expired)] == ["passed"] * 3, [
        row.detail.get("reason") for row in rows.values()]
    assert "made up" in rows[broken].detail["notes"][0]
    with pytest.raises(ValueError, match="not valid"):
        SPEC.validate_python({"kind": "browser", "steps": [{"action": "mock", "value": "{"}]})


async def test_more_kinds_of_fields(bench):
    case = bench.add({"kind": "browser", "start": "/form", "steps": [
        {"action": "select", "target": {"label": "Topics"}, "value": "Billing\nOther"},
        {"action": "choose", "target": {"label": "City"}, "value": "Berlin"},
        {"action": "upload", "target": {"css": "#file"}, "value": ".pdf"},
        {"action": "fill", "target": {"role": "textbox", "name": "Note"}, "value": "Rich text"},
        {"action": "click", "target": {"role": "button", "name": "Create"}},
        see("Billing+Other Berlin 1 Rich text", "[role=status]")]})
    _, _, rows = await bench.run(allow_writes=True)
    assert rows[case].status == "passed", rows[case].detail


def test_codes_links_and_risk():
    assert totp("JBSWY3DPEHPK3PXP", 0) == "282760"
    assert totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59) == "287082"  # RFC 6238, appendix B
    assert find_code("Your code for Acme is: 123456. Call 5550199.") == "123456"
    assert find_code("<b>998877</b> opens your account") == "998877"
    with pytest.raises(CodeMissing, match="several numbers"):
        find_code("Order 1234 of 5678")
    with pytest.raises(CodeMissing, match="no code"):
        find_code("Hello")
    with pytest.raises(CodeMissing, match="no link"):
        find_link("http://evil.example/reset", "https://shop.example", "reset")
    assert find_link('<a href="https://shop.example/reset?a=1&amp;b=2">', "https://shop.example",
                     "reset") == "https://shop.example/reset?a=1&b=2"
    assert Mock(url="/api/*/items").fits("GET", "http://x/api/7/items")
    assert not Mock(url="/api", method="POST").fits("GET", "http://x/api")
    link = SPEC.validate_python({"kind": "browser", "steps": [{"action": "open_link"}]})
    assert spec_risk(link) == "state_changing"
    assert "NotImplementedError" in python_code("x", link, "http://x")


async def test_speed_is_measured_and_slow_pages_are_findings(bench, office, tmp_path):
    office.slow = 2.0
    request = RunRequest(project_id="p", objective="Check the speed", audits=["performance"])
    meter = Meter(Budget(max_tools=100, max_seconds=60))
    async with BrowserRuntime(bench.settings, office.url, meter, tmp_path / "a") as first, \
            BrowserRuntime(bench.settings, office.url, meter, tmp_path / "a") as second:
        findings, summary = await Auditor(first, request, lambda *_: None).run(
            [f"{office.url}/slow", f"{office.url}/jumpy", f"{office.url}/orders"], 10, [second])
    found = {finding.evidence[0].rule: finding for finding in findings}
    assert set(found) == {"slow-server", "layout-shift"}, summary
    assert {finding.status for finding in findings} == {"verified"}
    assert sorted(summary["pages_audited"]) == sorted(
        f"{office.url}/{name}" for name in ("slow", "jumpy", "orders"))
    speed = {item["page_url"].rsplit("/", 1)[1]: item for item in summary["performance"]}
    assert speed["slow"]["first_byte_ms"] >= 1900
    assert speed["orders"]["requests"] >= 2 and speed["orders"]["largest_paint_ms"] is not None


async def test_skipped_paths_are_never_opened(bench, office, tmp_path):
    """Also not by a click or a script, because some pages act when they are opened."""
    meter = Meter(Budget(max_tools=200, max_seconds=60))
    async with BrowserRuntime(bench.settings, office.url, meter, tmp_path / "a") as browser:
        assert [browser.excluded, browser.is_excluded(office.url)] == [[], False]
        browser.excluded = ["/orders", "/*/delete"]
        assert browser.is_excluded(f"{office.url}/orders/7?x=1")
        assert browser.is_excluded(f"{office.url}/user/delete")
        assert not browser.is_excluded(f"{office.url}/orders-archive")
        assert not browser.is_excluded("http://localhost:1/orders")
        office.requests.clear()
        await browser.discover(8)
        assert f"{office.url}/form" in browser.visited_pages
        assert browser.page
        await browser.page.evaluate("() => { location.href = '/orders'; }")
        await browser.page.wait_for_timeout(500)
    assert "/orders" not in [path for _, path, *_ in office.requests]
    with pytest.raises(ValidationError):
        RunRequest(project_id="p", objective="Check it", exclude_paths=["admin"])


def test_space_limit_removes_the_oldest_runs(bench):
    started = now() - timedelta(days=3)
    with bench.store.session.begin() as session:
        for number, status in enumerate(("completed", "completed", "completed", "running")):
            session.add(Run(id=f"r{number}", project_id="p", status=status, request={}))
            session.flush()
            session.add(Event(run_id=f"r{number}", kind="completed", payload={},
                              created_at=started + timedelta(hours=number)))
            folder = bench.settings.artifact_dir / f"r{number}"
            folder.mkdir(parents=True)
            (folder / "a.png").write_bytes(b"x" * 600_000)
    assert purge_artifacts(bench.store, bench.settings) == []
    bench.settings.artifact_quota_mb = 1
    # A run that is still going keeps its files.
    assert purge_artifacts(bench.store, bench.settings) == ["r0", "r1", "r2"]
    assert (bench.settings.artifact_dir / "r3").is_dir()


class Script:
    """Answers like a model would, and keeps what it was shown."""

    def __init__(self, *moves):
        self.moves, self.shown = list(moves), []

    async def answer(self, system, payload, schema, max_output):
        seen = json.loads(payload)
        self.shown.append(seen)
        move = self.moves.pop(0)
        if "find" in move:
            name = move.pop("find")
            move["element"] = next(e["number"] for e in seen["elements"] if e.get("name") == name)
        return Answer(Move(**{"decision": "act", "action": "", "element": -1, "value": "",
                              "proof": "", "why": "Because", **move}).model_dump_json(), 100)

    async def models(self):
        return []

    async def close(self):
        pass


async def journey(bench, provider, **request):
    bench.runs += 1
    run_id = f"journey-{bench.runs}"
    with bench.store.session.begin() as session:
        session.add(Run(id=run_id, project_id="p", status="running", request={}))
    with bench.store.session() as session:
        project = session.get(Project, "p")
    return await run_journey(
        run_id, project, JourneyRequest(project_id="p", objective="Create a ticket", **request),
        bench.settings, bench.store, lambda *_: None, provider=provider)


async def test_journey_becomes_a_draft_test(bench):
    provider = Script(
        {"action": "click", "find": "Delete all"},
        {"action": "click", "find": "New ticket"},
        {"action": "fill", "find": "Note", "value": "Hello {{unique}}"},
        {"action": "click", "find": "Create"},
        {"decision": "reached", "proof": "This is not there"},
        {"decision": "reached", "proof": "0 Hello"},
    )
    report = await journey(bench, provider, allow_writes=True)
    found = report["journey"]
    assert report["status"] == "completed" and found["outcome"] == "reached", found
    assert "may delete" in found["steps"][0]["problem"]
    assert "not on the page" in found["steps"][4]["problem"]
    with bench.store.session() as session:
        case = session.get(Case, found["case_id"])
        assert case.status == "draft" and case.origin == "ai"
        assert [step["action"] for step in case.spec["steps"]] == [
            "click", "fill", "click", "expect_text"]
        assert "{{unique}}" in case.spec["steps"][1]["value"]
    assert all(item["status"] == "passed" for item in found["checked_again"])
    assert report["model_calls"] == 6


async def test_journey_without_permission_changes_nothing(bench, office):
    provider = Script({"action": "click", "find": "Send code"},
                      {"decision": "impossible", "why": "No code arrives"})
    report = await journey(bench, provider, start="/code")
    assert report["journey"]["outcome"] == "not_reached"
    assert report["journey"]["reason"] == "No code arrives"
    assert not [item for item in office.requests if item[0] != "GET"]
    with bench.store.session() as session:
        assert session.scalar(select(Case.id)) is None


def test_api_for_hooks_inputs_and_again(tmp_path, monkeypatch, database_url):
    from bugpilot_api import main
    from bugpilot_api import testing as routes
    from fastapi.testclient import TestClient

    settings = Settings(
        trusted_local_mode=True, allowed_origins="http://localhost:9", database_url=database_url,
        artifact_dir=tmp_path / "artifacts",
        allow_model_calls=False,
        session_state_encryption_key=Fernet.generate_key().decode(),
    )
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    token = add_operator(store)
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "store", store)
    for module in (main, routes):
        monkeypatch.setattr(module, "publish_pending", lambda *_: 0)
    client = TestClient(main.app, headers={"Authorization": "Bearer " + token})
    added = client.post("/projects", json={"name": "A", "url": "http://localhost:9"})
    assert added.status_code == 201, added.text
    project = added.json()["id"]
    spec = {"kind": "api", "requests": [{"path": "/", "assertions": [
        {"type": "status", "value": "200"}]}]}
    first = client.post(f"/projects/{project}/tests", json={"title": "One", "spec": spec}).json()
    wrong = client.post(f"/projects/{project}/tests", json={
        "title": "Two", "spec": spec, "hooks": {"setup": ["nothing"]}})
    assert wrong.status_code == 422
    second = client.post(f"/projects/{project}/tests", json={
        "title": "Two", "spec": spec, "hooks": {"setup": [first["id"]]}}).json()
    assert second["hooks"] == {"setup": [first["id"]], "cleanup": []}
    environment = {"name": "Local", "base_url": "http://localhost:9", "secrets": {"key": "value"},
                   "logins": [{"name": "Admin", "kind": "header", "secret": "key"}]}
    made = client.post(f"/projects/{project}/environments", json=environment)
    assert made.status_code == 201 and "value" not in made.text
    assert client.post(f"/projects/{project}/environments", json={
        **environment, "name": "B", "secrets": {}}).status_code == 422
    suite = client.post(f"/projects/{project}/suites", json={
        "name": "All", "case_ids": [second["id"]], "hooks": {"cleanup": [first["id"]]}}).json()
    assert suite["hooks"]["cleanup"] == [first["id"]]

    listed = client.get("/suites").json()
    assert [(s["name"], s["project_name"], s["ready"], s["last_run"]) for s in listed] == [
        ("All", "A", 1, None)]
    started = client.post("/test-runs", json={
        "project_id": project, "suite_id": suite["id"]}).json()["run_id"]
    assert client.get("/suites").json()[0]["last_run"]["id"] == started
    monkeypatch.setattr(main, "probe", lambda: {
        "database": True, "queue": False, "vector_store": True})
    assert client.get("/status").json() == {
        "database": True, "queue": False, "document_search": True, "workers": 0, "browser": None}

    run = client.post("/test-runs", json={"project_id": project}).json()["run_id"]
    assert client.post(f"/runs/{run}/again", json={}).status_code == 409
    # People repeat most of all the runs that did not get to their end.
    for status in ("failed", "cancelled", "flow_unfinished", "budget_exhausted"):
        with store.session.begin() as session:
            session.get(Run, run).status = status
        assert client.post(f"/runs/{run}/again", json={}).status_code == 201, status
    with store.session.begin() as session:
        session.get(Run, run).status = "completed"
        session.add(Execution(run_id=run, case_id=first["id"], case_version=1, status="passed"))
        session.add(Execution(run_id=run, case_id=second["id"], case_version=1, status="failed"))
        session.add(RunInput(id="q", run_id=run, title="Code", status="waiting",
                             expires_at=now() + timedelta(minutes=1)))
    again = client.post(f"/runs/{run}/again", json={"failed_only": True}).json()["run_id"]
    with store.session() as session:
        assert session.get(Run, again).request["case_ids"] == [second["id"]]
    assert client.get(f"/runs/{run}/inputs").json()[0]["title"] == "Code"
    assert client.post(f"/runs/{run}/inputs/q", json={"value": "123456"}).status_code == 200
    assert client.post(f"/runs/{run}/inputs/q", json={"value": "123456"}).status_code == 409
    assert client.get(f"/runs/{run}/inputs").json() == []
    with store.session() as session:
        stored = session.get(RunInput, "q").value
        assert "123456" not in stored and state_cipher(settings).decrypt(stored) == b"123456"
    hands = {"hands": [{"type": "text", "text": "my-password"}]}
    assert client.post(f"/runs/{run}/sign-in", json=hands).status_code == 409
    with store.session.begin() as session:
        session.add(RunInput(run_id=run, title="Sign in", status="waiting",
                             expires_at=now() + timedelta(minutes=1)))
    assert client.get(f"/runs/{run}/inputs").json() == []  # It has its own place on the page.
    assert client.post(f"/runs/{run}/sign-in", json=hands).status_code == 200
    with store.session() as session:
        sent = session.scalar(select(RunInput).where(RunInput.title == "hand")).value
        assert "my-password" not in sent
    assert client.post(f"/runs/{run}/sign-in", json={
        "hands": [{"type": "click", "x": 2, "y": 0}]}).status_code == 422
    assert client.post("/journeys", json={
        "project_id": project, "objective": "Create a ticket"}).status_code == 422
    assert SimpleNamespace(**client.get(f"/runs/{again}/summary").json()).kind == "tests"
    store.engine.dispose()
    assert os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
