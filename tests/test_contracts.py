"""OpenAPI import, version comparison, test generation, and the HTTP API around saved tests."""
import copy
import json

import pytest
from bugpilot_api import main
from bugpilot_core.api_tests import compare as check_value
from bugpilot_core.api_tests import read_path, schema_errors, status_matches
from bugpilot_core.config import Settings
from bugpilot_core.database import Base, Store
from bugpilot_core.openapi import ContractError, compare, generate_tests, operations, parse
from conftest import add_operator
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

SPEC = """
openapi: 3.0.3
info: {title: Shop, version: "1.0"}
servers: [{url: "https://shop.example/api"}]
components:
  schemas:
    Item:
      type: object
      required: [id, name]
      properties:
        id: {type: integer, minimum: 1}
        name: {type: string, minLength: 3, maxLength: 20}
        note: {type: string, nullable: true}
        parent: {$ref: "#/components/schemas/Item"}
    NewItem:
      type: object
      required: [name, size]
      properties:
        name: {type: string, minLength: 3}
        size: {type: string, enum: [small, large]}
        count: {type: integer, minimum: 2, exclusiveMinimum: true}
paths:
  /items:
    get:
      tags: [Items]
      summary: List items
      parameters: [{name: page, in: query, required: true, schema: {type: integer, minimum: 1}}]
      responses:
        200:
          description: ok
          content: {application/json: {schema: {type: array, items: {$ref: "#/components/schemas/Item"}}}}
    post:
      summary: Add an item
      security: [{bearer: []}]
      requestBody:
        required: true
        content: {application/json: {schema: {$ref: "#/components/schemas/NewItem"}}}
      responses: {201: {description: made}}
  /items/{id}:
    get:
      summary: Read an item
      parameters: [{name: id, in: path, required: true, schema: {type: integer}}]
      responses: {200: {description: ok}, 404: {description: none}}
"""


def test_reads_yaml_json_and_refuses_other_files():
    document = parse(SPEC)
    assert [item["id"] for item in operations(document)] == [
        "GET /items", "POST /items", "GET /items/{id}"]
    assert parse(json.dumps(document)) == document
    for bad in ("hello", "{}", "openapi: 3.0.0\npaths: {}", "a: [", "[1]"):
        with pytest.raises(ContractError):
            parse(bad)


def test_generated_values_fit_their_own_schema():
    made = {item["key"].split(":", 1)[1]: item for item in generate_tests(parse(SPEC), "Shop")}
    create = made["POST /items:success"]["spec"].requests[0]
    assert create.path == "/api/items"
    schema = next(o for o in operations(parse(SPEC)) if o["id"] == "POST /items")["body"]
    Draft202012Validator(schema).validate(create.body)
    assert made["POST /items:no-login"]["spec"].requests[0].authenticated is False
    assert "name" not in made["POST /items:missing-name"]["spec"].requests[0].body
    assert made["GET /items/{id}:success"]["needs"] == ["id"]
    assert made["GET /items:success"]["spec"].requests[0].query == {"page": 1}
    assert made["GET /items:missing-query-page"]["spec"].requests[0].query == {}


def test_breaking_changes_depend_on_direction():
    before = parse(SPEC)
    assert compare(before, before) == []
    after = copy.deepcopy(before)
    schemas = after["components"]["schemas"]
    del schemas["Item"]["properties"]["note"]
    schemas["Item"]["properties"]["color"] = {"type": "string"}
    schemas["NewItem"]["properties"]["size"]["enum"] = ["small"]
    schemas["NewItem"]["required"].append("count")
    del after["paths"]["/items/{id}"]
    changes = compare(before, after)
    breaking = {change["message"] for change in changes if change["severity"] == "breaking"}
    assert breaking == {"Operation removed", "Field note is no longer returned",
                        "Allowed values removed: large", "Field count became required"}
    assert "New field color" in {c["message"] for c in changes if c["severity"] == "compatible"}


def test_checks():
    body = {"items": [{"id": 1, "ok": True}]}
    assert read_path(body, "items[0].id") == 1
    assert read_path(body, "$.items[-1].ok") is True
    assert check_value("absent", read_path(body, "items[3].id"), None)
    assert not check_value("equals", True, 1)
    assert not check_value("above", "many", 3)
    assert status_matches("2xx, 404", 404) and not status_matches("2xx", 301)
    assert schema_errors({"type": "nonsense"}, 1)[0].startswith("The schema in this test")
    assert "missing" in schema_errors({"$ref": "http://127.0.0.1:9/x"}, 1)[0]


@pytest.fixture
def client(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins="*",
        artifact_dir=tmp_path, session_state_encryption_key=Fernet.generate_key().decode()))
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: None)
    with TestClient(main.app) as made:
        made.headers["Authorization"] = "Bearer " + "x" * 32
        yield made
    store.engine.dispose()


def test_contract_versions_and_generated_tests(client):
    project = client.post("/projects", json={"name": "Shop", "url": "http://localhost:3001"}).json()["id"]
    base = f"/projects/{project}/contracts"
    first = client.post(base, json={"name": "Shop", "content": SPEC}).json()
    assert (first["version"], first["operations"]) == (1, 3)
    assert client.post(base, json={"name": "Shop", "content": SPEC}).json()["id"] == first["id"]
    made = client.post(f"/contracts/{first['id']}/tests").json()
    assert made["created"] == len(made["case_ids"]) > 5
    again = client.post(f"/contracts/{first['id']}/tests").json()
    assert (again["created"], again["unchanged"]) == (0, made["created"])
    tests = client.get(f"/projects/{project}/tests").json()
    assert {t["status"] for t in tests if t["risk"] != "read_only"} == {"draft"}
    second = client.post(base, json={"name": "Shop", "content": SPEC.replace("minLength: 3}", "minLength: 12}")}).json()
    assert second["version"] == 2
    assert client.post(f"/contracts/{second['id']}/tests").json()["updated"] > 0
    assert client.post(base, json={"name": "Bad", "content": "no"}).status_code == 422


def test_cases_suites_versions_and_access(client):
    project = client.post("/projects", json={"name": "Shop", "url": "http://localhost:3001"}).json()["id"]
    spec = {"kind": "api", "requests": [{"path": "/a", "assertions": [{"type": "status", "value": 200}]}]}
    case = client.post(f"/projects/{project}/tests", json={"title": "Read", "spec": spec}).json()
    assert case["risk"] == "read_only"
    spec["requests"][0]["method"] = "DELETE"
    changed = client.patch(f"/tests/{case['id']}", json={"spec": spec, "risk": "read_only"}).json()
    assert (changed["version"], changed["risk"]) == (2, "destructive")
    restored = client.post(f"/tests/{case['id']}/versions/1/restore").json()
    assert (restored["version"], restored["risk"]) == (3, "read_only")
    assert [v["version"] for v in client.get(f"/tests/{case['id']}/versions").json()] == [3, 2, 1]
    assert "def test_saved_case" in client.get(f"/tests/{case['id']}/code").json()["code"]
    outside = {"kind": "api", "requests": [{"path": "//evil.example/x"}]}
    assert client.post(f"/projects/{project}/tests", json={"title": "x", "spec": outside}).status_code == 422

    suites = f"/projects/{project}/suites"
    suite = client.post(suites, json={"name": "Smoke", "category": "smoke", "case_ids": [case["id"]]}).json()
    assert client.post(suites, json={"name": "Smoke"}).status_code == 409
    assert client.post(suites, json={"name": "B", "case_ids": ["unknown"]}).status_code == 422
    run = client.post("/test-runs", json={"project_id": project, "suite_id": suite["id"]})
    assert run.status_code == 201
    run_id = run.json()["run_id"]
    assert client.get(f"/runs/{run_id}/summary").json()["kind"] == "tests"
    assert client.get("/runs/summaries").json()[0]["id"] == run_id
    assert client.get(f"/runs/{run_id}/export/junit").headers["content-type"] == "application/xml"

    environment = client.post(f"/projects/{project}/environments", json={
        "name": "Staging", "kind": "staging", "base_url": "http://localhost:3001",
        "secrets": {"authorization": "Bearer abcdef"}})
    assert environment.json()["secret_names"] == ["authorization"]
    assert "abcdef" not in environment.text

    link = client.post("/users", json={"name": "Other", "email": "other@example.com"}).json()["code"]
    token = client.post("/password", json={
        "code": link, "password": "a long password"}).json()["token"]
    other = {"Authorization": f"Bearer {token}"}
    for path in (f"/tests/{case['id']}", f"/projects/{project}/tests", suites,
                 f"/projects/{project}/environments", f"/runs/{run_id}/tests"):
        assert client.get(path, headers=other).status_code == 404
    assert client.get("/findings", headers=other).json() == []
    assert client.post("/test-runs", headers=other, json={"project_id": project}).status_code == 404
    client.post(f"/runs/{run_id}/cancel")
