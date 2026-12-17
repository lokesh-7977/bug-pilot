"""Testing a whole application: every kind of page, every field and every form, with limits."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest
from bugpilot_core.agent import run_agent
from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, RunRequest
from pydantic import ValidationError

PAGE = """<!doctype html><html lang="en"><head><title>{path}</title>
<meta name="viewport" content="width=device-width"></head><body>
<nav aria-label="Main"><button aria-expanded="false" onclick="toggle(this, 'more')">Purchase</button>
<div id="more" hidden><a href="/orders">Orders</a></div><a href="/">Home</a>
<a href="/clients">Clients</a> <button onclick="fetch('/bye')">Log out</button></nav>
<script>function toggle(b, id) {{ const e = document.getElementById(id); e.hidden = !e.hidden;
 b.setAttribute('aria-expanded', String(!e.hidden)); }}
async function send(url, data) {{ const r = await fetch(url, {{method: 'POST', body: data}});
 said.textContent = r.ok ? 'Created successfully' : 'Name is invalid'; }}</script>
<main><h1>{path}</h1>{body}<p role="status" id="said"></p></main></body></html>"""
PAGES = {
    "/": """<label>Period <select onchange="undefinedThing.load()"><option value="">All</option>
<option>June</option></select></label> <label>Search <input type="search"></label>
<button onclick="null.total">Totals</button>""",
    "/clients": "".join(f'<a href="/clients/{n}">Client {n}</a> ' for n in range(1, 7)) + """
<button aria-haspopup="dialog" onclick="box.hidden = false">Add client</button>
<div role="dialog" aria-label="New client" id="box" hidden><label>Client name
<input id="client" required></label><button type="button" onclick="box.hidden = true">Close</button>
<button type="button" onclick="send('/save-client', client.value)">Save</button></div>""",
    "/orders": """<form onsubmit="event.preventDefault(); send('/save-order', item.value)">
<label>Item <input id="item" required maxlength="20"></label><button>Create order</button></form>
<form onsubmit="event.preventDefault(); send('/pay', '1')"><label>Amount <input type="number"></label>
<button>Pay invoice</button></form>""",
}
CLIENT = """<form onsubmit="event.preventDefault(); send('/overwrite', '1')">
<label>Client name <input value="Real customer"></label><button>Update</button></form>"""


@pytest.fixture
def shop():
    calls: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            calls.append(("GET", path))
            body = CLIENT if path.startswith("/clients/") else PAGES.get(path)
            data = PAGE.format(path=path, body=body or "").encode()
            self.send_response(200 if body else 404)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            calls.append(("POST", self.path))
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", calls
    server.shutdown()
    server.server_close()


async def test_every_page_field_and_form_is_used(shop, tmp_path):
    url, calls = shop
    events = []
    report = await run_agent(
        "whole", url,
        RunRequest(project_id="p", objective="Test everything", whole_site=True,
                   authorize_synthetic_submissions=True, audits=["runtime"],
                   budget=Budget(max_tools=2000, max_seconds=300, max_pages=30, max_scenarios=40,
                                 max_candidate_findings=50)),
        Settings(trusted_local_mode=True, allowed_origins=url, artifact_dir=tmp_path),
        lambda kind, body: events.append((kind, body)))
    assert report["status"] == "completed", (report["error"], report["stop"])
    assert report["model_calls"] == 0 and report["provider"] == "none"

    # The menu called "Purchase" was opened, and of the six clients only two.
    paths = [urlsplit(page).path for page in report["pages"]]
    assert {"/", "/clients", "/orders"} <= set(paths)
    assert len([path for path in paths if path.startswith("/clients/")]) == 2
    assert report["coverage"]["similar_pages"] == 4
    menu = [item["control"]["name"] for item in report["app_map"]["states"]]
    assert menu.count("Purchase") == 1

    # Forms with and without <form> were sent. Paying, overwriting and leaving never happened.
    labels = {form["index"]: form["submit_label"] for form in report["forms"]}
    tested = {labels[item["form_index"]] for item in report["scenario_results"]
              if item["status"] in {"passed", "failed"}}
    assert tested == {"Save", "Create order"}, report["scenario_results"]
    sent = {path for method, path in calls if method == "POST"}
    assert sent == {"/save-client", "/save-order"}
    assert ("GET", "/bye") not in calls
    reasons = {item["name"]: item["reason"] for item in report["app_map"]["unexplored"]
               if item["role"] == "form"}
    assert "pays" in reasons["Pay invoice"] and "overwrite" in reasons["Update"]

    # Fields outside forms were used, and what broke was repeated before it was reported.
    assert report["coverage"]["fields_used"] == report["coverage"]["fields_found"] == 2
    found = {item["title"] for item in report["findings"]
             if item["category"] == "inputs" and item["status"] == "verified"}
    assert found == {"Using a field causes an error: the field Period",
                     "Using a control causes an error: the button Totals"}
    # The empty name was accepted, although the field is required.
    assert any(item["category"] != "inputs" for item in report["findings"])
    assert [body["number"] for kind, body in events if kind == "page_opened"] == list(
        range(1, len(paths) + 1))
    # Like a person: a form is filled in when its page is open, before the next page. All fields
    # are filled in correctly first.
    kinds = [kind for kind, _ in events]
    first = kinds.index("scenario_result")
    assert "page_opened" in kinds[first:]
    assert events[first][1]["expected"] == "accept"
    assert "looking" not in report
    assert len({item["dataset_id"] for item in report["scenario_results"]}) == len(
        report["scenario_results"])


def test_whole_site_needs_permission():
    with pytest.raises(ValidationError, match="permission"):
        RunRequest(project_id="p", objective="Test everything", whole_site=True)


@pytest.mark.parametrize("url,kind", [
    ("http://a/clients/17?tab=1", "/clients/:id"),
    ("http://a/x/d05819c7-b941-4a03-86f8-91913873f2f8/edit", "/x/:id/edit"),
    ("http://a/sales/proforma-invoice", "/sales/proforma-invoice"),
    ("http://a/", ""),
])
def test_pages_that_differ_only_in_their_record_are_alike(url, kind):
    assert BrowserRuntime.kind_of(url) == kind
