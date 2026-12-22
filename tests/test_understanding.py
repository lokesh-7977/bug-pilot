"""Requirements, source code, the application map with its coverage, and AI test drafts."""
import io
import json
import threading
import zipfile
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from bugpilot_api import main
from bugpilot_cli import main as command
from bugpilot_cli import source
from bugpilot_cli.client import Client
from bugpilot_core.budget import BudgetExceeded, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, Decision
from bugpilot_core.database import Base, Event, Execution, Run, Store
from bugpilot_core.model import ModelError, ask, connect
from bugpilot_core.requirements import DocumentError, extract, read_document
from bugpilot_core.source_code import SourceError, analyse, normalise
from conftest import add_operator
from docx import Document
from fastapi.testclient import TestClient

TOKEN = "x" * 32
RULES = """# Cart
A coupon can only be applied once per order. We like coupons.

The total must include tax,
even when the cart is empty.

## Acceptance criteria
- Removing the last item empties the cart
- [ ] The button says Checkout

# Accounts
Given a signed-out visitor
When they open /orders
Then the sign-in page appears
"""


@pytest.fixture
def api(tmp_path, monkeypatch, database_url):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store, TOKEN)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        _env_file=None, trusted_local_mode=True, allowed_origins="*",
        artifact_dir=tmp_path, database_url=database_url))
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: None)
    monkeypatch.setattr("bugpilot_api.understanding.ingest", lambda *a: None)
    monkeypatch.setattr("bugpilot_api.understanding.remove_source", lambda *a: False)
    with TestClient(main.app) as made:
        made.headers["Authorization"] = f"Bearer {TOKEN}"
        made.store = store
        yield made
    store.engine.dispose()


def project_of(api):
    return api.post("/projects", json={"name": "Shop", "url": "http://localhost:3001"}).json()["id"]


def test_rules_are_taken_word_for_word_and_descriptions_are_left_out():
    found = extract(RULES)
    assert [(rule["feature"], rule["text"]) for rule in found] == [
        ("Cart", "A coupon can only be applied once per order."),
        ("Cart", "The total must include tax, even when the cart is empty."),
        ("Cart", "Removing the last item empties the cart"),
        ("Cart", "The button says Checkout"),
        ("Accounts", "Given a signed-out visitor When they open /orders "
                     "Then the sign-in page appears"),
    ]


def test_rules_about_who_may_see_something_are_found():
    text = "Orders are only shown to their owner. We are only getting started."
    assert "Orders are only shown to their owner." in [rule["text"] for rule in extract(text)]


def test_documents_of_every_kind_are_read():
    word = Document()
    word.add_heading("Cart", 1)
    word.add_paragraph("The total must include tax.")
    table = word.add_table(1, 2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Stock", "An item must be in stock"
    file = io.BytesIO()
    word.save(file)
    assert [rule["text"] for rule in extract(read_document("a.docx", file.getvalue()))] == [
        "The total must include tax.", "Stock | An item must be in stock"]
    story = json.dumps([{"title": "Login", "acceptance_criteria": ["Wrong passwords are refused"]}])
    assert extract(read_document("a.json", story.encode()))[0]["text"] == "Wrong passwords are refused"
    for name, content in (("a.exe", b"x"), ("a.pdf", b"not a pdf"), ("a.docx", b"PK"),
                          ("a.txt", b"  "), ("a.json", b"{")):
        with pytest.raises(DocumentError):
            read_document(name, content)


def simple_pdf(text):
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % p for p in places)
    return out + b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % start


def test_pdf_text_is_read():
    text = read_document("rules.pdf", simple_pdf("A coupon can only be applied once."))
    assert extract(text)[0]["text"] == "A coupon can only be applied once."


def test_importing_again_keeps_reviews_and_marks_changes(api):
    project = project_of(api)

    def send(text):
        return api.post(f"/projects/{project}/documents", data={"name": "PRD"},
                        files={"file": ("prd.md", text)}).json()

    assert send(RULES)["added"] == 5
    path = f"/projects/{project}/requirements"
    rows = api.get(path).json()
    assert {row["status"] for row in rows} == {"proposed"}
    assert api.post(f"{path}/review", json={"ids": [row["id"] for row in rows],
                                            "status": "accepted"}).json() == {"updated": 5}
    changed = RULES.replace("once per order", "twice per order").replace(
        "- Removing the last item empties the cart\n", "")
    result = send(changed)
    assert (result["added"], result["changed"], result["unchanged"], result["outdated"]) == (
        0, 1, 3, 1)
    after = {row["key"]: row for row in api.get(path).json()}
    assert (after["REQ-1"]["status"], after["REQ-1"]["version"]) == ("proposed", 2)
    assert "once per order" in after["REQ-1"]["history"][0]["text"]
    assert after["REQ-2"]["status"] == "accepted" and after["REQ-3"]["status"] == "outdated"
    typed = api.post(path, json={"text": "Names may contain spaces", "feature": "Accounts"}).json()
    assert (typed["key"], typed["status"]) == ("REQ-6", "accepted")
    assert api.delete(f"/projects/{project}/documents?source=PRD").json()["requirements"] == 5
    assert len(api.get(path).json()) == 1


SOURCE = {
    "shop-main/package.json": json.dumps({"dependencies": {"next": "15", "express": "5"}}),
    "shop-main/app/(shop)/products/[id]/page.tsx": "export default function P() {}",
    "shop-main/app/api/orders/route.ts": "export async function POST() {}\nexport const GET = 1",
    "shop-main/src/routes/cart.tsx": "createFileRoute('/_app/cart')({})",
    "shop-main/server/index.js": "app.get('/health', x)\naxios.get('/nothing')\nrouter.delete(`/items/:id`, y)",
    "shop-main/api/main.py": "router = APIRouter(prefix='/v1')\n@router.get('/users/{user_id}')\n"
                             "def user(): ...\n@app.route('/old', methods=['GET', 'POST'])\ndef o(): ...\n",
    "shop-main/api/urls.py": "urlpatterns = [path('help/<int:pk>/', v), path('x/', include('y'))]",
    "shop-main/api/broken.py": "def (",
    "shop-main/tests/test_api.py": "@app.get('/only-in-tests')\ndef t(): ...",
    "shop-main/node_modules/lib/index.js": "app.get('/library', x)",
}


def pack(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return out.getvalue()


def test_source_code_shows_pages_and_endpoints():
    found = analyse(pack(SOURCE))
    routes = {f"{r['method']} {r['path']}".strip(): r for r in found["routes"]}
    assert set(routes) == {
        "/products/{id}", "/cart", "GET /api/orders", "POST /api/orders", "GET /health",
        "DELETE /items/{id}", "GET /v1/users/{user_id}", "GET /old", "POST /old", "ANY /help/{pk}",
    }
    assert (routes["GET /v1/users/{user_id}"]["file"], routes["GET /health"]["line"]) == (
        "api/main.py", 1)
    assert found["frameworks"] == ["Express", "Next.js"]
    assert (found["unreadable_files"], found["test_files"]) == (1, 1)
    assert normalise("/a/$id/[...rest]/:x?") == "/a/{id}/{rest}/{x}"
    for bad in (b"no zip", pack({"a.txt": "x"})):
        with pytest.raises(SourceError):
            analyse(bad)


SPEC = {"openapi": "3.0.0", "info": {"title": "Shop", "version": "1"}, "paths": {
    "/api/orders": {"get": {"tags": ["Orders"], "summary": "List orders",
                            "responses": {"200": {"description": "ok"}}}}}}


def observed(api, project):
    """A finished page scan, as the worker stores it."""
    run = api.post("/runs", json={"project_id": project, "objective": "Check the pages"}).json()["id"]
    url = "http://localhost:3001"
    with api.store.session.begin() as session:
        session.add(Event(run_id=run, kind="discovery", payload={
            "app_map": {"pages": [
                {"url": f"{url}/", "status": 200, "title": "Shop", "headings": ["Welcome"]},
                {"url": f"{url}/products/7", "status": 200, "title": "Lamp", "headings": []},
                {"url": f"{url}/gone", "status": 404, "title": "", "headings": []}]},
            "forms": [{"index": 0, "page_url": f"{url}/", "page_form_index": 0,
                       "submit_label": "Subscribe", "fields": [{"label": "Email"}]}]}))
        row = session.get(Run, run)
        row.status = "completed"
        row.report = {"audit": {"pages_audited": [f"{url}/"]}}
    return run


def test_map_joins_sources_and_counts_only_real_tests(api):
    project = project_of(api)
    path = f"/projects/{project}/map"
    empty = api.get(path).json()
    assert empty["items"] == [] and empty["pages"]["total"] == 0
    assert api.post(f"/projects/{project}/source",
                    files={"file": ("shop.zip", pack(SOURCE))}).status_code == 201
    api.post(f"/projects/{project}/contracts", json={"name": "API", "content": json.dumps(SPEC)})
    observed(api, project)
    items = {item["key"]: item for item in api.get(path).json()["items"]}
    assert "page /gone" not in items and "page /products/7" not in items
    lamp = items["page /products/{id}"]
    assert {place["source"] for place in lamp["places"]} == {"observed", "code"}
    orders = items["GET /api/orders"]
    assert {place["source"] for place in orders["places"]} == {"specification", "code"}
    assert (orders["title"], orders["feature"], orders["state"]) == (
        "List orders", "Orders", "untested")
    assert items["page /"]["checked"] and items["page /"]["state"] == "untested"
    assert items["form / 0"]["fields"] == ["Email"]

    rule = api.post(f"/projects/{project}/requirements", json={"text": "Orders are listed"}).json()
    api.post(f"/projects/{project}/requirements", json={"text": "Lamps are sold"})
    case = api.post(f"/projects/{project}/tests", json={
        "title": "Orders", "requirements": [rule["key"]], "spec": {"kind": "api", "requests": [
            {"path": "/api/orders?page=2", "assertions": [{"type": "status", "value": 200}]}]}},
    ).json()["id"]
    run = api.post("/test-runs", json={"project_id": project}).json()["run_id"]
    with api.store.session.begin() as session:
        session.add(Execution(run_id=run, case_id=case, case_version=1, status="passed"))
    now = api.get(path).json()
    assert next(i for i in now["items"] if i["key"] == "GET /api/orders")["state"] == "passing"
    assert now["requirements"] == {"total": 2, "tested": 1, "passing": 1, "failing": 0}
    assert now["untested_requirements"] == ["REQ-2"]
    assert api.get(f"/projects/{project}/requirements").json()[0]["tests"] == 1

    made = api.post(f"{path}/tests").json()
    assert made["created"] == 1  # Only "/": the other page has a parameter.
    draft = api.get(f"/tests/{made['case_ids'][0]}").json()
    assert draft["status"] == "draft" and draft["spec"]["steps"][0]["target"]["name"] == "Welcome"
    assert api.post(f"{path}/tests").json()["created"] == 0

    total = now["endpoints"]["total"]
    api.patch(path, json={"key": "GET /health", "hidden": True, "feature": "Operations"})
    edited = api.get(path).json()
    assert edited["endpoints"]["total"] == total - 1
    assert next(i for i in edited["items"] if i["key"] == "GET /health")["feature"] == "Operations"
    with api.store.session.begin() as session:
        session.get(Run, run).status = "completed"
    assert api.delete(f"/projects/{project}").status_code == 200


def test_command_line_sends_source_files_only(api, tmp_path, monkeypatch, capsys):
    project_of(api)
    folder = tmp_path / "shop"
    for name, text in {**SOURCE, "shop-main/.env": "SECRET=1", "shop-main/key.pem": "x"}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    packed, count = source.pack(folder / "shop-main")
    names = zipfile.ZipFile(io.BytesIO(packed)).namelist()
    assert count == len(names) and not {n for n in names if "env" in n or "pem" in n
                                        or "node_modules" in n}

    class Bridge(Client):
        def __init__(self):
            super().__init__("http://bugpilot", TOKEN)
            self.http = api

    monkeypatch.setattr(command, "Client", Bridge)
    assert command.main(["source", "Shop", str(folder / "shop-main")]) == 0
    assert "GET     /health  server/index.js:1" in capsys.readouterr().out
    assert command.main(["coverage", "Shop"]) == 0
    assert "requirements  unknown" in capsys.readouterr().out
    assert command.main(["source", "Shop", str(tmp_path / "none")]) == 2


# AI providers. The servers below speak each provider's real protocol over HTTP.

@pytest.fixture
def provider():
    class Handler(BaseHTTPRequestHandler):
        def handle_any(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size)) if size else None
            server.got.append((self.path, dict(self.headers), body))
            status, value = server.answers.pop(0)
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = handle_any

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.got, server.answers = [], []
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def reply(kind, text, tokens=100):
    if kind == "anthropic":
        return {"id": "m", "type": "message", "role": "assistant", "model": "m",
                "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": tokens - 10, "output_tokens": 10}}
    if kind == "gemini":
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}],
                "usageMetadata": {"totalTokenCount": tokens}}
    return {"choices": [{"message": {"role": "assistant", "content": text}}],
            "usage": {"total_tokens": tokens}}


def ai_settings(kind, url, **values):
    return Settings(**{
        "_env_file": None, "ai_provider": kind, "ai_model": "claude-opus-5-5"
        if kind == "anthropic" else "model-1", "ai_api_key": "" if kind == "ollama" else "secret",
        "ai_base_url": url, "ai_max_token_rate": "0" if kind == "ollama" else "10",
        "allow_model_calls": True, **values})


@pytest.mark.parametrize("kind", ["gemini", "openai", "anthropic", "ollama"])
async def test_every_provider_answers_in_the_requested_form_and_is_metered(provider, kind, monkeypatch):
    monkeypatch.setattr("bugpilot_core.model.PAUSE", 0)
    settings = ai_settings(kind, provider.url)
    good = json.dumps({"dataset_id": "a", "summary": "Next", "plan": []})
    provider.answers = [(503, {"error": {"message": "busy"}}), (200, reply(kind, good))]
    meter = Meter(Budget())
    model = connect(settings)
    try:
        decision = await ask(model, meter, settings.ai.rate, "System", {"x": 1}, Decision, 1000)
        assert decision.dataset_id == "a" and meter.model_calls == 2
        if kind != "ollama":
            # The failed attempt stays reserved at its worst case. The good one costs 100 tokens.
            assert meter.cost > Decimal("0.001")
        provider.answers = [(200, reply(kind, "{}")), (200, reply(kind, "nonsense"))]
        with pytest.raises(ModelError, match="requested form"):
            await ask(model, meter, settings.ai.rate, "System", {}, Decision, 1000)
        # A busy provider gets more time than other failures, but not for ever.
        busy = (503, {"error": {"message": "busy"}})
        provider.answers = [busy, busy, busy, (200, reply(kind, good))]
        assert (await ask(model, meter, settings.ai.rate, "System", {}, Decision, 1000)).summary == "Next"
        provider.answers = [busy] * 4
        with pytest.raises(ModelError, match="busy"):
            await ask(model, Meter(Budget()), settings.ai.rate, "System", {}, Decision, 1000)
        provider.answers = [(401, {"error": {"message": "bad key"}})]
        sent = len(provider.got)
        with pytest.raises(ModelError, match="bad key"):
            await ask(model, meter, settings.ai.rate, "System", {}, Decision, 1000)
        assert len(provider.got) == sent + 1  # A wrong key is not tried again.
        tight = Meter(Budget(max_tokens=1000))
        with pytest.raises(BudgetExceeded):
            await ask(model, tight, settings.ai.rate, "System", {}, Decision, 1000)
        assert len(provider.got) == sent + 1
    finally:
        await model.close()
    request = provider.got[0][2]
    if kind == "openai":
        schema = request["response_format"]["json_schema"]["schema"]
        assert set(schema["required"]) == {"dataset_id", "summary", "plan"}
    if kind == "anthropic":
        assert request["output_config"]["format"]["type"] == "json_schema"
        assert "temperature" not in request


async def test_gemini_gets_the_reasoning_setting_of_its_generation(provider):
    """Newer models answer 400 to a budget of 0. Seen with the real service on 2026-12-17."""
    good = json.dumps({"dataset_id": "a", "summary": "Next", "plan": []})
    for name, expected in (
        ("gemini-2.5-flash", {"thinking_budget": 0}), ("gemini-3.5-flash-lite", {"thinking_level": "LOW"}),
        ("gemini-4-neon", {"thinking_level": "LOW"}), ("gemini-flash-latest", None),
    ):
        settings = ai_settings("gemini", provider.url, ai_model=name)
        provider.answers = [(200, reply("gemini", good))]
        model = connect(settings)
        await ask(model, Meter(Budget()), settings.ai.rate, "System", {}, Decision, 1000)
        await model.close()
        assert provider.got[-1][2]["generationConfig"].get("thinkingConfig") == expected, name


def test_models_need_a_key_a_price_and_consent():
    def reason(**values):
        return ai_settings("openai", "", **values).ai_blocked()

    assert reason() is None
    assert "ALLOW_MODEL_CALLS" in reason(allow_model_calls=False)
    assert "AI_API_KEY" in reason(ai_api_key="")
    assert "AI_MAX_TOKEN_RATE" in reason(ai_max_token_rate=None)
    assert "GEMINI_API_KEY" in Settings(_env_file=None, allow_model_calls=True).ai_blocked()


def draft(**values):
    return {"title": "Coupon counts once", "requirements": ["REQ-1"], "priority": "high",
            "why": "It is the rule", "kind": "browser", "start": "/", "requests": [], "steps": [
                {"action": "fill", "find_by": "label", "role": "", "target": "Email", "value": "a"},
                {"action": "expect_text", "find_by": "test_id", "role": "", "target": "total",
                 "value": "90"}], **values}


def test_ai_drafts_wait_for_a_person_and_invented_ones_are_dropped(api, provider, monkeypatch):
    project = project_of(api)
    assert api.post(f"/projects/{project}/plan/suggest", json={}).status_code == 503
    monkeypatch.setattr(main, "settings", ai_settings(
        "openai", provider.url, trusted_local_mode=True, allowed_origins="*",
        max_authorized_run_cost_usd="1", database_url="sqlite://"))
    assert api.post(f"/projects/{project}/plan/suggest", json={}).status_code == 422
    observed(api, project)
    api.post(f"/projects/{project}/requirements", json={"text": "A coupon counts once"})
    api.post(f"/projects/{project}/requirements", json={"text": "It should be fast"})
    provider.answers = [(200, reply("openai", json.dumps({"tests": [
        draft(start="http://localhost/", steps=[
            {"action": "open", "find_by": "", "role": "", "target": "", "value": "http://localhost/"},
            *draft()["steps"],
            {"action": "expect_visible", "find_by": "text", "role": "", "target": "Saved", "value": ""},
            {"action": "expect_text", "find_by": "text", "role": "", "target": "Done", "value": ""},
            {"action": "expect_text", "find_by": "", "role": "", "target": "", "value": "Thanks"},
            {"action": "expect_hidden", "find_by": "text", "role": "", "target": "Oops", "value": ""},
        ]), draft(start="/invented"), draft(steps=draft()["steps"][:1]),
        draft(requirements=["REQ-9"]),
        draft(kind="api", requests=[{"method": "GET", "path": "/none", "body": "",
                                     "expected_status": "200", "json_path": "", "json_value": ""}]),
    ], "unclear": [{"requirement": "REQ-2", "question": "How fast?"}]})))]
    result = api.post(f"/projects/{project}/plan/suggest", json={}).json()
    assert (result["created"], len(result["discarded"])) == (1, 4)
    assert result["unclear"] == [{"requirement": "REQ-2", "question": "How fast?"}]
    case = api.get(f"/tests/{result['case_ids'][0]}").json()
    assert (case["status"], case["requirements"]) == ("draft", ["REQ-1"])
    assert "guessed" in case["status_reason"] and "“90”" in case["status_reason"]
    # Part of a text is enough, and a check that cannot fail is dropped.
    assert [(s["action"], s["target"]["css"], s["value"]) for s in case["spec"]["steps"][3:]] == [
        ("expect_new_text", "", word) for word in ("Saved", "Done", "Thanks")]
    # Seen with a real model: an address with a host that does not exist.
    assert (case["spec"]["start"], case["spec"]["steps"][0]["value"]) == ("/", "/")
    # A draft is not coverage.
    assert api.get(f"/projects/{project}/map").json()["requirements"]["tested"] == 0
    provider.answers = [(200, {"data": [{"id": "other"}]}), (200, {"data": [{"id": "model-1"}]})]
    assert api.get("/ai/check").json()["works"] is False
    assert api.get("/ai/check").json()["works"] is True


def test_document_parts_fit_the_embedding_model():
    from bugpilot_core.knowledge import MAX_CHUNK_CHARS, chunk_markdown

    content = "# Orders\n\n" + "An order needs a valid address. " * 200 + "\n\n# Refunds\n\nLast rule."
    chunks = chunk_markdown("rules.md", content)
    assert max(map(len, chunks)) <= MAX_CHUNK_CHARS
    # Nothing is lost, and the longest allowed document still fits.
    assert "".join("".join(chunks).split()) == "".join(content.split())
    assert "end" in chunk_markdown("long.md", "word " * 39_000 + "end")[-1]
