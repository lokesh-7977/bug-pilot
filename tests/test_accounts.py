"""Signing in with email and password."""
from datetime import timedelta

import pytest
from bugpilot_api import main
from bugpilot_core import accounts
from bugpilot_core.config import Settings
from bugpilot_core.database import (
    AuditLog,
    Base,
    Credential,
    Project,
    Store,
    User,
    now,
)
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

PASSWORD = "correct horse battery"
REAL_MEMORY = accounts.MEMORY_KIB
OWNER = {"name": "Olivia", "email": "Olivia@Example.com", "password": PASSWORD}


@pytest.fixture
def api(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        _env_file=None, trusted_local_mode=True, allowed_origins="*", artifact_dir=tmp_path,
        session_state_encryption_key=Fernet.generate_key().decode()))
    with TestClient(main.app) as client:
        client.store = store
        yield client
    store.engine.dispose()


def call(api, method, path, body=None, token=None, expect=None):
    answer = api.request(method, path, json=body,
                         headers={"Authorization": f"Bearer {token}"} if token else {})
    if expect is not None:
        assert answer.status_code == expect, (method, path, answer.status_code, answer.text)
    return answer.json()


@pytest.fixture
def olivia(api):
    return call(api, "POST", "/setup", OWNER, expect=201)["token"]


def test_the_operator_makes_the_first_account_and_only_once(api, monkeypatch):
    # What an operator with the old access token owned has no owner, and belongs to this account.
    with api.store.session.begin() as session:
        session.add(Project(id="p", name="Shop", url="http://localhost:1"))
    assert call(api, "GET", "/setup") == {"needed": True}
    call(api, "GET", "/projects", expect=401)
    for wrong in ({"password": "short"}, {"password": "aaaaaaaaaaaa"}, {"email": "olivia"},
                  {"password": "olivia@example.com"}):
        call(api, "POST", "/setup", {**OWNER, **wrong}, expect=422)
    made = call(api, "POST", "/setup", OWNER, expect=201)
    assert made["me"] == {"id": None, "name": "Olivia", "email": "olivia@example.com", "operator": True}
    assert [item["id"] for item in call(api, "GET", "/projects", token=made["token"])] == ["p"]
    assert call(api, "GET", "/setup") == {"needed": False}
    call(api, "POST", "/setup", {**OWNER, "email": "other@example.com", "name": "Other"}, expect=409)
    # Where strangers may reach the API, only the server itself can make the first account.
    with api.store.session.begin() as session:
        for table in (Credential, User):
            for row in session.scalars(select(table)):
                session.delete(row)
            session.flush()
    monkeypatch.setattr(main.settings, "trusted_local_mode", False)
    call(api, "POST", "/setup", OWNER, expect=403)


def test_only_the_right_password_signs_in(api, olivia, monkeypatch):
    good = {"email": " OLIVIA@example.com", "password": PASSWORD}
    first = call(api, "POST", "/sign-in", good, expect=200)["token"]
    wrong = call(api, "POST", "/sign-in", {**good, "password": "something else"}, expect=401)
    unknown = call(api, "POST", "/sign-in", {**good, "email": "nobody@example.com"}, expect=401)
    # The same words, so nobody learns which addresses have an account.
    assert wrong == unknown
    with api.store.session() as session:
        user = session.get(User, accounts.OPERATOR)
        stored = {row.secret_hash for row in session.scalars(select(Credential))}
        assert PASSWORD not in user.password_hash and first not in stored
        assert "user.sign_in" in session.scalars(select(AuditLog.action)).all()
    for _ in range(12):
        last = api.post("/sign-in", json={**good, "password": "something else"}).status_code
    assert last == 429
    # Somebody else can still sign in meanwhile.
    call(api, "POST", "/sign-in", {**good, "email": "nobody@example.com"}, expect=401)
    call(api, "POST", "/sign-out", token=first, expect=200)
    call(api, "GET", "/me", token=first, expect=401)
    with api.store.session.begin() as session:
        for row in session.scalars(select(Credential)):
            row.expires_at = now() - timedelta(seconds=1)
    call(api, "GET", "/me", token=olivia, expect=401)


def test_passwords_are_stored_as_owasp_recommends(monkeypatch):
    monkeypatch.setattr(accounts, "MEMORY_KIB", REAL_MEMORY)
    stored = accounts.hash_password(PASSWORD)
    assert stored.startswith("$argon2id$v=19$m=47104,t=2,p=1$") and stored != accounts.hash_password(PASSWORD)
    # Costs come from the stored value, so raising them later locks nobody out.
    monkeypatch.setattr(accounts, "MEMORY_KIB", 8)
    assert accounts.password_matches(PASSWORD, stored)
    assert not accounts.password_matches(PASSWORD + " ", stored)
    assert not accounts.password_matches(PASSWORD, None)


def test_people_choose_their_password_with_a_link_that_works_once(api, olivia):
    kim = {"name": "Kim", "email": "kim@example.com"}
    made = call(api, "POST", "/users", kim, olivia, 201)
    call(api, "POST", "/users", {**kim, "name": "Kim 2"}, olivia, 409)
    call(api, "GET", "/me", token=made["code"], expect=401)
    signed_in = call(api, "POST", "/password", {"code": made["code"], "password": PASSWORD}, expect=200)
    assert signed_in["me"]["operator"] is False
    call(api, "POST", "/password", {"code": made["code"], "password": PASSWORD}, expect=404)
    call(api, "GET", "/users", token=signed_in["token"], expect=403)
    # Forgotten: a new link replaces an unused one, and ends every sign-in when it is used.
    old = call(api, "POST", f"/users/{made['id']}/password-link", token=olivia, expect=200)["code"]
    new = call(api, "POST", f"/users/{made['id']}/password-link", token=olivia, expect=200)["code"]
    call(api, "POST", "/password", {"code": old, "password": PASSWORD}, expect=404)
    call(api, "GET", "/me", token=signed_in["token"], expect=200)
    again = call(api, "POST", "/password", {"code": new, "password": "another password"}, expect=200)
    call(api, "GET", "/me", token=signed_in["token"], expect=401)
    (row,) = call(api, "GET", "/users", token=olivia)
    assert (row["name"], row["email"], row["has_password"]) == ("Kim", "kim@example.com", True)
    call(api, "DELETE", f"/users/{made['id']}", token=olivia, expect=200)
    call(api, "GET", "/me", token=again["token"], expect=401)
    call(api, "POST", "/sign-in", {"email": kim["email"], "password": "another password"}, expect=401)
    # Nobody can lock the operator out.
    call(api, "DELETE", f"/users/{accounts.OPERATOR}", token=olivia, expect=404)


def test_a_new_password_ends_the_other_sign_ins(api, olivia):
    other = call(api, "POST", "/sign-in", {"email": OWNER["email"], "password": PASSWORD})["token"]
    change = {"current": PASSWORD, "password": "a different password"}
    call(api, "POST", "/me/password", {**change, "current": "guess"}, olivia, 422)
    call(api, "POST", "/me/password", change, olivia, 200)
    call(api, "GET", "/me", token=olivia, expect=200)
    call(api, "GET", "/me", token=other, expect=401)
    profile = {"name": "Olivia B", "email": "o@example.com", "password": change["password"]}
    assert call(api, "PATCH", "/me", profile, olivia, 200)["email"] == "o@example.com"


def test_tokens_of_tools_work_with_projects_but_not_with_accounts(api, olivia):
    made = call(api, "POST", "/me/tokens", {"name": "CI", "expires_in_days": 5}, olivia, 201)
    tool = made["token"]
    (listed,) = call(api, "GET", "/me/tokens", token=olivia)
    assert listed["name"] == "CI" and "token" not in listed
    call(api, "POST", "/projects", {"name": "Shop", "url": "http://localhost:1"}, tool, 201)
    for method, path, body in (
        ("POST", "/me/tokens", {"name": "More"}),
        ("POST", "/users", {"name": "Eve", "email": "eve@example.com"}),
        ("DELETE", f"/me/tokens/{made['id']}", None),
        ("POST", "/me/password", {"current": PASSWORD, "password": "a different password"}),
    ):
        call(api, method, path, body, tool, 403)
    # It stays when the person signs out, because the tool goes on working.
    call(api, "POST", "/sign-out", token=tool, expect=200)
    call(api, "GET", "/me", token=tool, expect=200)
    call(api, "DELETE", f"/me/tokens/{made['id']}", token=olivia, expect=200)
    call(api, "GET", "/me", token=tool, expect=401)
