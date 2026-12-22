"""Signing in with email and password, and keys that only the database holds, encrypted."""
import runpy
from datetime import timedelta

import pytest
from bugpilot_api import main
from bugpilot_core import accounts, connections
from bugpilot_core.config import Settings
from bugpilot_core.database import (
    AuditLog,
    Base,
    Connection,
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
AI = {"ai_provider": "openai", "ai_model": "m-1", "ai_max_token_rate": "2", "key": "sk-secret-0123456789"}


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


def test_tokens_of_tools_work_with_projects_but_not_with_accounts_or_keys(api, olivia):
    made = call(api, "POST", "/me/tokens", {"name": "CI", "expires_in_days": 5}, olivia, 201)
    tool = made["token"]
    (listed,) = call(api, "GET", "/me/tokens", token=olivia)
    assert listed["name"] == "CI" and "token" not in listed
    call(api, "POST", "/projects", {"name": "Shop", "url": "http://localhost:1"}, tool, 201)
    for method, path, body in (
        ("POST", "/me/tokens", {"name": "More"}), ("PUT", "/connections/ai", AI),
        ("POST", "/users", {"name": "Eve", "email": "eve@example.com"}),
        ("DELETE", "/connections/ai", None), ("DELETE", f"/me/tokens/{made['id']}", None),
        ("POST", "/me/password", {"current": PASSWORD, "password": "a different password"}),
    ):
        call(api, method, path, body, tool, 403)
    # It stays when the person signs out, because the tool goes on working.
    call(api, "POST", "/sign-out", token=tool, expect=200)
    call(api, "GET", "/me", token=tool, expect=200)
    call(api, "DELETE", f"/me/tokens/{made['id']}", token=olivia, expect=200)
    call(api, "GET", "/me", token=tool, expect=401)


def test_keys_are_encrypted_and_never_come_back(api, olivia):
    assert call(api, "GET", "/capabilities", token=olivia)["form_testing"] is False
    answer = call(api, "PUT", "/connections/ai", AI, olivia, 200)
    assert AI["key"] not in str(answer) and answer["ai"]["hint"] == "6789"
    with api.store.session() as session:
        row = session.get(Connection, "ai")
        assert AI["key"] not in f"{row.secret}{row.options}" and row.updated_by == "Olivia"
    setup = call(api, "GET", "/capabilities", token=olivia)
    assert setup["form_testing"] and (setup["provider"], setup["model"]) == ("openai", "m-1")
    assert connections.apply(api.store, main.settings).ai.key == AI["key"]
    # Another model keeps the key. Another server must not receive it.
    change = {**AI, "ai_model": "m-2", "key": None}
    call(api, "PUT", "/connections/ai", change, olivia, 200)
    assert connections.apply(api.store, main.settings).ai.model == "m-2"
    for wrong in ({"ai_provider": "gemini"}, {"ai_base_url": "https://elsewhere.example"},
                  {"ai_max_token_rate": None}):
        call(api, "PUT", "/connections/ai", {**change, **wrong}, olivia, 422)
    call(api, "PUT", "/connections/github", {
        "key": "ghp_0123456789", "github_repositories": "acme/shop, acme/shop"}, olivia, 200)
    assert call(api, "GET", "/capabilities", token=olivia)["github_repositories"] == ["acme/shop"]
    call(api, "PUT", "/connections/github", {"github_repositories": "no name"}, olivia, 422)
    call(api, "DELETE", "/connections/ai", token=olivia, expect=200)
    assert call(api, "GET", "/capabilities", token=olivia)["form_testing"] is False


def test_a_key_opens_only_with_the_installation_key_and_in_its_own_place(api, olivia):
    call(api, "PUT", "/connections/ai", AI, olivia, 200)
    with api.store.session.begin() as session:
        row = session.get(Connection, "ai")
        session.add(Connection(name="github", options={"github_repositories": "a/b"}, secret=row.secret))
    assert connections.apply(api.store, main.settings).github_token == ""
    main.settings.session_state_encryption_key = Fernet.generate_key().decode()
    assert call(api, "GET", "/connections", token=olivia)["ai"]["unreadable"] is True
    assert "key" in call(api, "GET", "/capabilities", token=olivia)["form_testing_reason"]
    main.settings.session_state_encryption_key = ""
    assert call(api, "GET", "/connections", token=olivia)["can_save"] is False
    call(api, "PUT", "/connections/ai", AI, olivia, 422)


def test_the_environment_cannot_supply_a_key(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "from-the-environment")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    file = tmp_path / ".env"
    file.write_text("GITHUB_TOKEN=from-the-file\nALLOW_MODEL_CALLS=true\nWEB_ORIGIN=http://a.example\n")
    settings = Settings(_env_file=file)
    assert (settings.ai_api_key, settings.github_token, settings.allow_model_calls) == ("", "", False)
    assert (settings.log_level, settings.web_origin) == ("DEBUG", "http://a.example")


def test_old_keys_move_from_the_file_into_the_database(api, tmp_path):
    script = runpy.run_path("infrastructure/scripts/import_env_keys.py")
    file = tmp_path / ".env"
    old = ("# mine\r\nAPI_TOKEN=abc\r\nGEMINI_API_KEY=old-key-0123\r\nGEMINI_MODEL=gem\r\n"
           "GEMINI_MAX_TOKEN_RATE=3\r\nALLOW_MODEL_CALLS=true\r\nLOG_LEVEL=INFO\r\n")
    file.write_bytes((old + "GITHUB_TOKEN=ghp_alone\r\n").encode())
    with pytest.raises(ValueError, match="GITHUB_TOKEN"):
        script["move"](file, api.store, main.settings)
    assert b"old-key-0123" in file.read_bytes()
    with api.store.session() as session:
        assert session.get(Connection, "ai") is None
    file.write_bytes(old.encode())
    assert script["move"](file, api.store, main.settings) == ["ai"]
    assert file.read_bytes() == b"# mine\r\nLOG_LEVEL=INFO\r\n"
    stored = connections.apply(api.store, main.settings)
    assert (stored.ai.provider, stored.ai.model, stored.ai.key) == ("gemini", "gem", "old-key-0123")
    assert stored.ai_blocked() is None
