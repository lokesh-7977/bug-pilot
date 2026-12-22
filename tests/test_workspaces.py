"""Roles, invitations, limits, the audit log, and that nobody reaches another team's data."""
from datetime import timedelta

import pytest
from bugpilot_api import main
from bugpilot_core import access
from bugpilot_core.config import Settings
from bugpilot_core.database import AiUsage, Base, Case, Invitation, Run, Store, now
from conftest import add_operator
from fastapi.testclient import TestClient
from sqlalchemy import select

TOKEN = "x" * 32
PASSWORD = "a long password"
SPEC = {"kind": "api", "requests": [
    {"path": "/health", "assertions": [{"type": "status", "value": 200}]}]}


@pytest.fixture
def api(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store, TOKEN)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        _env_file=None, trusted_local_mode=True, allowed_origins="*",
        artifact_dir=tmp_path, database_url=database_url, allow_model_calls=True, ai_provider="openai",
        ai_model="m", ai_api_key="k", ai_max_token_rate="1", max_authorized_run_cost_usd="1",
        session_state_dir=tmp_path / "sessions"))
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: None)
    with TestClient(main.app) as client:
        client.store = store
        yield client
    store.engine.dispose()


def person(api, token):
    def call(method, path, body=None, expect=None):
        response = api.request(method, path, json=body,
                               headers={"Authorization": f"Bearer {token}"} if token else {})
        if expect is not None:
            assert response.status_code == expect, (method, path, response.status_code, response.text)
        return response.json()
    return call


@pytest.fixture
def team(api):
    """A workspace with one person in each role, and a project in it."""
    boss = person(api, TOKEN)
    space = boss("POST", "/workspaces", {"name": "Shop team"}, 201)["id"]
    people = {"operator": boss}
    for role in access.ROLES:
        code = boss("POST", f"/workspaces/{space}/invitations", {"role": role}, 201)["code"]
        joined = person(api, None)("POST", "/join", {
            "code": code, "name": role.title(), "email": f"{role}@example.com",
            "password": PASSWORD}, 201)
        people[role] = person(api, joined["token"])
    project = people["owner"]("POST", "/projects", {
        "name": "Shop", "url": "http://localhost:3001", "workspace_id": space}, 201)["id"]
    link = boss("POST", "/users", {"name": "Stranger", "email": "stranger@example.com"}, 201)["code"]
    stranger = person(api, None)("POST", "/password", {"code": link, "password": PASSWORD})["token"]
    return people | {"stranger": person(api, stranger)}, space, project


def test_evaluation_access_is_project_scoped(api, team):
    people, _, project = team
    path = f"/projects/{project}/v1/evaluations"
    for role, status in (("viewer", 403), ("developer", 403), ("stranger", 404)):
        people[role]("GET", path, expect=status)
        people[role]("POST", path+"?dataset=development", expect=status)
        people[role]("POST", path+"/unknown/cancel", expect=status)


def test_every_changing_route_names_the_permission_it_needs():
    """A new route without an entry falls back to the strictest permission. This finds it."""
    free = {  # These check for themselves who may use them.
        "create_project", "create_workspace", "update_workspace", "delete_workspace",
        "update_member", "remove_member", "invite", "withdraw_invitation", "join", "sign_in",
        "decide_approval", "execute_approval", "reconcile_approval", "create_user",
        "renew_link", "deactivate_user", "set_up", "choose_password", "sign_out", "update_me",
        "change_password", "create_tool_token", "delete_tool_token", "connect_ai",
        "connect_github", "connect_qdrant", "disconnect",
    }
    changing = {
        operation["operationId"] for methods in main.app.openapi()["paths"].values()
        for method, operation in methods.items() if method != "get"}
    known = set(access.NEEDS) | free
    assert not [name for name in changing
                if not any(name.startswith(f"{item}_") for item in known)]


def test_roles_decide_on_the_server(api, team):
    people, _, project = team
    test = people["qa"]("POST", f"/projects/{project}/tests", {"title": "Up", "spec": SPEC}, 201)
    assert test["status"] == "approved"
    attempts = {
        "view": ("GET", f"/projects/{project}/map", None),
        "run": ("POST", "/test-runs", {"project_id": project}),
        "write": ("POST", f"/projects/{project}/suites", {"name": "{role}", "case_ids": []}),
        "approve": ("DELETE", f"/tests/{test['id']}/pictures", None),
        "configure": ("PATCH", f"/projects/{project}", {"name": "Shop"}),
    }
    for role in access.ROLES:
        for permission, (method, path, body) in attempts.items():
            if body and body.get("name") == "{role}":
                body = {**body, "name": role}
            response = people[role](method, path, body)
            allowed = permission in access.GRANTS[role]
            assert ("which does not allow this" not in str(response.get("detail"))) is allowed, (
                role, permission, response)
    for who in ("viewer", "developer", "qa"):
        people[who]("DELETE", f"/projects/{project}", expect=403)
    # Strangers learn nothing, not even that something exists.
    for method, path, body in attempts.values():
        people["stranger"](method, path, body, 404)
    for path in ("/projects", "/runs", "/runs/summaries", "/findings", "/approvals", "/workspaces"):
        assert people["stranger"]("GET", path, expect=200) == []
    assert people["stranger"]("GET", "/metrics/summary")["runs_total"] == 0
    assert people["viewer"]("GET", "/metrics/summary")["runs_total"] > 0


def test_developers_write_drafts_that_others_approve(api, team):
    people, _, project = team
    path = f"/projects/{project}/tests"
    draft = people["developer"]("POST", path, {"title": "Mine", "spec": SPEC}, 201)
    assert draft["status"] == "draft"
    people["developer"]("PATCH", f"/tests/{draft['id']}", {"status": "approved"}, 403)
    people["qa"]("PATCH", f"/tests/{draft['id']}", {"status": "approved"}, 200)
    # Weakening an approved test sends it back for approval.
    weaker = {"kind": "api", "requests": [{"path": "/", "assertions": [
        {"type": "status", "value": 500}]}]}
    changed = people["developer"]("PATCH", f"/tests/{draft['id']}", {"spec": weaker}, 200)
    assert changed["status"] == "draft"
    rule = people["developer"]("POST", f"/projects/{project}/requirements", {"text": "It works"}, 201)
    assert rule["status"] == "proposed"
    people["developer"]("PATCH", f"/requirements/{rule['id']}", {"status": "accepted"}, 403)
    people["qa"]("PATCH", f"/requirements/{rule['id']}", {"status": "accepted"}, 200)


def test_restricted_environments_are_for_administrators(api, team):
    people, _, project = team
    people["qa"]("POST", f"/projects/{project}/tests", {"title": "Up", "spec": SPEC}, 201)
    place = people["administrator"]("POST", f"/projects/{project}/environments", {
        "name": "Live", "base_url": "http://localhost:3001", "restricted": True}, 201)["id"]
    body = {"project_id": project, "environment_id": place}
    people["qa"]("POST", "/test-runs", body, 403)
    # The project address is the same site, so leaving the environment out is no way around it.
    people["qa"]("POST", "/test-runs", {"project_id": project}, 403)
    people["qa"]("POST", "/runs", {"project_id": project, "objective": "Check the pages"}, 403)
    nightly = people["administrator"]("POST", f"/projects/{project}/schedules", {
        "name": "Nightly", "cron": "0 3 * * *", "environment_id": place}, 201)["id"]
    people["qa"]("POST", f"/schedules/{nightly}/run", expect=403)
    people["administrator"]("POST", "/test-runs", body, 201)


def test_members_owners_and_leaving(api, team):
    people, space, project = team
    path = f"/workspaces/{space}/members"
    ids = {row["role"]: row["user_id"] for row in people["viewer"]("GET", path, expect=200)}
    people["viewer"]("PATCH", f"{path}/{ids['viewer']}", {"role": "owner"}, 403)
    people["administrator"]("PATCH", f"{path}/{ids['administrator']}", {"role": "owner"}, 403)
    people["administrator"]("DELETE", f"{path}/{ids['owner']}", expect=403)
    people["administrator"]("POST", f"/workspaces/{space}/invitations", {"role": "owner"}, 403)
    people["owner"]("PATCH", f"{path}/{ids['owner']}", {"role": "viewer"}, 409)
    people["administrator"]("PATCH", f"{path}/{ids['viewer']}", {"role": "qa"}, 200)
    people["developer"]("DELETE", f"{path}/{ids['developer']}", expect=200)
    people["developer"]("GET", f"/projects/{project}", expect=404)
    people["stranger"]("GET", path, expect=404)
    people["owner"]("DELETE", f"/workspaces/{space}", expect=409)
    moved = people["owner"]("POST", f"/projects/{project}/workspace", {"workspace_id": None}, 200)
    assert moved["role"] == "owner" and moved["workspace_name"] is None
    people["qa"]("GET", f"/projects/{project}", expect=404)
    people["administrator"]("DELETE", f"/workspaces/{space}", expect=403)
    people["owner"]("DELETE", f"/workspaces/{space}", expect=200)


def test_invitations_work_once_and_expire(api, team):
    people, space, _ = team
    path = f"/workspaces/{space}/invitations"
    code = people["administrator"]("POST", path, {"role": "qa", "note": "Kim"}, 201)["code"]
    (listed,) = people["administrator"]("GET", path, expect=200)
    assert listed["note"] == "Kim" and "code" not in listed
    nobody = person(api, None)
    new = {"email": "new@example.com", "password": PASSWORD}
    nobody("POST", "/join", {"code": code}, 422)
    nobody("POST", "/join", {"code": code, "name": "New", **new, "password": "short"}, 422)
    nobody("POST", "/join", {"code": code, "name": "Viewer", **new}, 409)
    nobody("POST", "/join", {"code": code, "name": "New", **new, "email": "viewer@example.com"}, 409)
    joined = people["stranger"]("POST", "/join", {"code": code}, 201)
    assert joined["token"] is None and joined["role"] == "qa"
    nobody("POST", "/join", {"code": code, "name": "Second", **new}, 404)
    late = people["owner"]("POST", path, {}, 201)
    with api.store.session.begin() as session:
        session.get(Invitation, late["id"]).expires_at = now() - timedelta(minutes=1)
    nobody("POST", "/join", {"code": late["code"], "name": "Late", **new}, 404)
    gone = people["owner"]("POST", path, {}, 201)
    people["owner"]("DELETE", f"{path}/{gone['id']}", expect=200)
    nobody("POST", "/join", {"code": gone["code"], "name": "Gone", **new}, 404)


def test_limits_belong_to_the_workspace(api, team):
    people, space, project = team
    path, run = f"/workspaces/{space}", {"project_id": project, "objective": "Check the pages"}
    people["owner"]("PATCH", path, {"monthly_ai_usd": 100}, 403)
    people["operator"]("PATCH", path, {"max_active_runs": 1, "monthly_ai_usd": 0.5}, 200)
    first = people["qa"]("POST", "/runs", run, 201)["id"]
    # Another member of the same workspace shares the limit.
    people["developer"]("POST", "/runs", run, 429)
    with api.store.session.begin() as session:
        row = session.get(Run, first)
        row.status, row.report = "completed", {"estimated_cost_usd": 0.3}
        session.add(AiUsage(project_id=project, workspace_id=space, cost_usd=0.05))
    assert people["viewer"]("GET", "/workspaces")[0]["spent_this_month_usd"] == 0.35
    forms = {**run, "authorize_synthetic_submissions": True}
    refused = people["qa"]("POST", "/runs", {**forms, "budget": {"max_cost_usd": 0.2}}, 422)
    assert "$0.35 of $0.50" in refused["detail"]
    people["qa"]("POST", "/runs", {**forms, "budget": {"max_cost_usd": 0.1}}, 201)
    assert people["viewer"]("GET", "/workspaces")[0]["spent_this_month_usd"] == 0.45


def test_audit_log_is_searchable_and_separate(api, team):
    people, space, project = team
    people["qa"]("POST", f"/projects/{project}/tests", {"title": "Up", "spec": SPEC}, 201)
    person(api, None)("POST", "/sign-in", {"email": "QA@example.com ", "password": PASSWORD}, 200)
    other = people["stranger"]("POST", "/projects", {"name": "Own", "url": "http://localhost:1"}, 201)
    rows = people["administrator"]("GET", f"/audit-log?workspace_id={space}", expect=200)
    assert {row["action"] for row in rows} >= {"project.create", "test.create", "member.join"}
    assert other["id"] not in {row["resource"] for row in rows}
    (found,) = people["administrator"]("GET", f"/audit-log?workspace_id={space}&q=test create")
    assert (found["actor_name"], found["project_name"]) == ("Qa", "Shop")
    older = people["administrator"]("GET", f"/audit-log?workspace_id={space}&before={rows[0]['id']}")
    assert older[0]["id"] < rows[0]["id"]
    people["viewer"]("GET", f"/audit-log?workspace_id={space}", expect=403)
    people["administrator"]("GET", "/audit-log", expect=403)
    people["stranger"]("GET", f"/audit-log?workspace_id={space}", expect=404)
    assert "user.sign_in" in {row["action"] for row in people["operator"]("GET", "/audit-log")}


def test_ids_of_other_teams_do_not_open_anything(api, team):
    """Every route with an id answers 404 to a stranger, whatever it would do."""
    people, _, project = team
    qa = people["qa"]
    case = qa("POST", f"/projects/{project}/tests", {"title": "Up", "spec": SPEC}, 201)["id"]
    suite = qa("POST", f"/projects/{project}/suites", {"name": "All", "case_ids": [case]}, 201)["id"]
    run = qa("POST", "/test-runs", {"project_id": project}, 201)["run_id"]
    ids = {"{project_id}": project, "{case_id}": case, "{suite_id}": suite, "{run_id}": run}
    checked = 0
    for path, methods in main.app.openapi()["paths"].items():
        real = path
        for name, value in ids.items():
            real = real.replace(name, value)
        if real == path or "{" in real or "get" not in methods:
            continue
        required = [item["name"] for item in methods["get"].get("parameters", ())
                    if item["in"] == "query" and item["required"]]
        query = "&".join(f"{name}=abc" for name in required)
        people["stranger"]("GET", f"{real}?{query}", expect=404)
        checked += 1
    assert checked >= 20
    with api.store.session() as session:
        assert session.scalar(select(Case.id)) == case
