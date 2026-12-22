"""Product knowledge: every claim has a source, nothing is approved by itself, contradictions and
open questions are shown, and corrections of people survive."""
import pytest
from bugpilot_api import main
from bugpilot_core import product_store
from bugpilot_core.config import Settings
from bugpilot_core.database import (
    Base,
    Environment,
    Event,
    KnowledgeChunk,
    Project,
    Requirement,
    Run,
    Store,
)
from bugpilot_core.limits import Limit, differences, read_limit
from bugpilot_core.product import Known, derive, entity_name, singular
from conftest import add_operator
from fastapi.testclient import TestClient
from sqlalchemy import select

SITE = "http://shop.test"


def field(label: str, kind: str = "text", **more) -> dict:
    return {"label": label, "kind": kind, "required": False, "min_length": -1, "max_length": -1, **more}


def form(submit: str, page: str, *fields: dict, **more) -> dict:
    return {"submit_label": submit, "page_url": SITE + page, "fields": list(fields), "index": 0,
            "run_id": "r", **more}


def rule(number: int, text: str, status: str = "accepted", feature: str = "") -> dict:
    return {"key": f"REQ-{number}", "title": text[:80], "text": text, "feature": feature,
            "status": status, "version": 1, "source": "", "line": None}


EMPLOYEE = form("Create employee", "/employees", field("Full name *", required=True, max_length=80),
                field("Work email", "email"), field("Monthly salary", "number", max_value="100000"),
                field("Department", "select"), reveal=[{"name": "Add employee"}])
DEPARTMENT = form("Save", "/departments/new", field("Name", min_length=2))


def found(known: Known, kind: str) -> dict:
    return {item.key: item for item in derive(known) if item.kind == kind}


@pytest.mark.parametrize(("text", "limit"), [
    ("The password must have at least 12 characters.", {"min_length": 12}),
    ("Monthly salary is between 1,000 and 250,000.", {"min_value": "1000", "max_value": "250000"}),
    ("Notes may have up to 500 characters and are optional.", {"max_length": 500, "required": False}),
    ("The name is required and must not exceed 80 characters.", {"max_length": 80, "required": True}),
    ("Orders ship within 3 days.", {}), ("Version 2 of the form replaces version 1.", {}),
])
def test_limits_are_read_from_sentences(text, limit):
    assert read_limit(text).said() == limit


def test_silence_is_not_a_contradiction():
    assert differences(Limit(max_length=5), Limit(min_length=2)) == []
    assert differences(Limit(max_length=5), Limit(max_length=6)) == [("longest length", 5, 6)]


def test_entities_are_read_from_forms_and_joined_by_their_lists():
    assert [singular(word) for word in ("employees", "categories", "addresses", "status")] == [
        "employee", "category", "address", "status"]
    assert entity_name(form("Save changes", "/employees/17")) == "Employee"
    entities = found(Known(forms=[
        EMPLOYEE, DEPARTMENT, form("Sign in", "/login", field("Password", "password")),
        form("Search", "/employees", field("Search"))]), "entity")
    assert set(entities) == {"employee", "department"}
    assert [item["name"] for item in entities["employee"].data["fields"]] == [
        "Full name", "Work email", "Monthly salary", "Department"]
    assert [(link.relation, link.key) for link in entities["employee"].links] == [
        ("has a department", "department")]
    assert entities["employee"].status == "observed" and entities["employee"].sources[0].run_id == "r"


def test_people_come_from_rules_and_only_accepted_ones_are_approved():
    known = Known(requirements=[
        rule(1, "Only HR managers can edit a salary."),
        rule(2, "Admins may delete employees.", "proposed"),
        rule(3, "As a team lead, I want to approve leave so that plans stay correct.", "proposed"),
        rule(4, "Employees can see salaries.", "rejected"),
        rule(5, "The employee number is printed on the card.")],
        logins=[{"name": "Auditor", "environment": "Staging"}])
    roles = found(known, "role")
    assert {key: item.status for key, item in roles.items()} == {
        "auditor": "approved", "hr manager": "approved", "administrator": "inferred"}
    assert found(known, "persona")["team lead"].data["goals"] == [
        "approve leave so that plans stay correct"]
    assert found(known, "gap")["roles without login"].data["items"] == ["Administrator", "HR manager"]


def test_contradictions_name_both_sides():
    known = Known(
        forms=[EMPLOYEE, DEPARTMENT],
        requirements=[rule(1, "The monthly salary of an employee must not exceed 250,000."),
                      rule(2, "The full name can have up to 80 characters."),
                      rule(3, "The full name can have up to 60 characters.", "proposed"),
                      rule(4, "A name must have at least 5 characters.")],
        contracts=[{"name": "Staff API", "version": 3, "operations": [{
            "id": "POST /api/employees", "method": "POST", "path": "/api/employees", "secured": True,
            "body": {"required": ["fullName"], "properties": {
                "fullName": {"type": "string", "maxLength": 120},
                "workEmail": {"type": "string"}}}}]}])
    conflicts = found(known, "conflict").values()
    assert all(item.status == "disputed" and len(item.sources) == 2 for item in conflicts)
    sides = {tuple((side["says"], side["value"]) for side in item.data["sides"]) for item in conflicts}
    assert sides == {
        (("REQ-1", "250000"), ("The page", "100000")), (("REQ-3", "60"), ("The page", "80")),
        (("REQ-2", "80"), ("REQ-3", "60")),
        (("Staff API, POST /api/employees", "120"), ("The page", "80"))}


def test_open_questions_are_not_answered_by_guessing():
    gaps = found(Known(forms=[EMPLOYEE]), "gap")
    assert gaps["uniqueness"].data["items"] == ["Employee, Work email"]
    assert gaps["uniqueness"].status == "unknown" and "version" in gaps and "purpose" in gaps
    answered = Known(forms=[EMPLOYEE], has_code=True, requirements=[
        rule(1, "The work email must be unique.")], documents=[
        {"source": "README.md", "text": "# Staff\n\nStaff keeps the records of all people in a firm."}])
    assert not {"uniqueness", "version", "purpose"} & set(found(answered, "gap"))
    assert found(answered, "purpose")["purpose"].status == "inferred"


@pytest.fixture
def client(database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins=SITE))
    with store.session.begin() as session:
        session.add(Project(id="p", name="Shop", url=SITE))
        session.add(Project(id="other", name="Other", url=SITE))
        session.flush()
        session.add(Run(id="r", project_id="p", request={}))
        session.add(Requirement(project_id="p", number=1, status="accepted", feature="Staff",
                                title="Salary", text="The monthly salary must not exceed 250,000."))
        session.add(KnowledgeChunk(project_id="p", source="README.md", ordinal=0, content_hash="1",
                                   content="Staff keeps the records of all people in a firm."))
        session.add(Environment(project_id="p", name="Test", kind="staging", base_url=SITE,
                                logins=[{"name": "HR", "kind": "session"}]))
        session.flush()
        session.add(Event(run_id="r", kind="discovery", payload={
            "forms": [EMPLOYEE], "app_map": {"pages": [{"url": f"{SITE}/employees"}]}}))
    with TestClient(main.app) as client:
        client.headers["Authorization"] = "Bearer " + "x" * 32
        yield client
    store.engine.dispose()


def test_knowledge_is_derived_again_when_a_source_changes(client):
    def facts() -> dict:
        return {(item["kind"], item["key"]): item for item in
                client.get("/projects/p/product").json()["facts"]}

    first = facts()
    assert first["rule", "REQ-1"]["status"] == "approved"
    assert first["entity", "employee"]["links"] == []
    assert next(item for (kind, _), item in first.items() if kind == "conflict")["status"] == "disputed"
    assert {item["type"] for item in client.get("/projects/p/product").json()["sources"]} == {
        "requirement", "document", "observed"}
    # The same form in another run is no new version.
    with main.store.session.begin() as session:
        session.add(Run(id="r2", project_id="p", request={}))
        session.flush()
        session.add(Event(run_id="r2", kind="discovery", payload={
            "forms": [EMPLOYEE], "app_map": {"pages": [{"url": f"{SITE}/employees"}]}}))
    again = facts()
    assert again["entity", "employee"]["version"] == 1
    assert again["entity", "employee"]["sources"][0]["run_id"] == "r2"
    with main.store.session.begin() as session:
        row = session.scalars(select(Requirement)).one()
        row.text, row.version, row.updated_at = (
            "The monthly salary must not exceed 100,000.", 2, product_store.now())
    later = facts()
    assert later["rule", "REQ-1"]["version"] == 2
    gone = next(item for (kind, _), item in later.items() if kind == "conflict")
    assert gone["status"] == "stale"


def test_a_person_corrects_and_is_never_overruled_silently(client):
    facts = client.get("/projects/p/product").json()["facts"]
    entity = next(item for item in facts if item["kind"] == "entity")
    path = f"/projects/p/product/{entity['id']}"
    fixed = client.patch(path, json={"name": "Person", "status": "approved", "version": 1,
                                     "note": "Contractors too"}).json()
    assert (fixed["name"], fixed["status"], fixed["version"]) == ("Person", "approved", 2)
    assert fixed["history"][0]["name"] == "Employee"
    assert client.patch(path, json={"name": "X1", "version": 1}).status_code == 409
    assert client.get(f"/projects/other/product/{entity['id']}").status_code == 404
    with main.store.session.begin() as session:
        session.add(Run(id="r3", project_id="p", request={}))
        session.flush()
        session.add(Event(run_id="r3", kind="discovery", payload={"forms": [
            form("Create employee", "/employees", field("Badge colour"))], "app_map": {}}))
    client.get("/projects/p/product")
    seen = client.get(path).json()
    assert (seen["name"], seen["status"], seen["outdated_correction"]) == ("Person", "disputed", True)
    assert client.delete(path).status_code == 409

    made = client.post("/projects/p/product", json={"kind": "role", "name": "Dealer"}).json()
    assert made["status"] == "approved" and made["sources"][0]["type"] == "person"
    client.get("/projects/p/product")
    assert client.get(f"/projects/p/product/{made['id']}").json()["status"] == "approved"
    assert client.delete(f"/projects/p/product/{made['id']}").status_code == 204
    assert b"Person" in client.get("/projects/p/product/export").content
