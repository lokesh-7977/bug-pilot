"""The keys of the services that BugPilot uses. People save them in the dashboard.

The database holds them encrypted. The key that opens them, SESSION_STATE_ENCRYPTION_KEY, is not in
the database, so a copy of the database alone gives none of them away.
"""
import json
import re
from decimal import Decimal
from typing import Literal

from cryptography.fernet import InvalidToken
from pydantic import Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.config import ProviderName, Settings
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import Connection, Store, now
from bugpilot_core.sessions import state_cipher

Name = Literal["ai", "github", "qdrant"]
# The setting that receives the key of each service.
SECRETS: dict[str, str] = {
    "ai": "ai_api_key", "github": "github_token", "qdrant": "qdrant_api_key"}


class KeyInput(StrictModel):
    # Null keeps the saved key.
    key: str | None = Field(default=None, min_length=8, max_length=500)

    @field_validator("key")
    @classmethod
    def printable(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        if value and not re.fullmatch(r"[\x21-\x7e]+", value):
            raise ValueError("A key has no spaces or special symbols")
        return value

    def options(self) -> dict:
        return self.model_dump(mode="json", exclude={"key"})


class AiInput(KeyInput):
    ai_provider: ProviderName
    ai_model: str = Field(min_length=1, max_length=200)
    # US dollars for a million tokens, at least the highest of the input and output price.
    ai_max_token_rate: Decimal | None = Field(default=None, ge=0, le=10_000)
    # For Ollama, a proxy, or another server with the OpenAI interface.
    ai_base_url: str = Field(default="", max_length=2048)
    allow_model_calls: bool = True

    @model_validator(mode="after")
    def complete(self):
        self.ai_model = self.ai_model.strip()
        self.ai_base_url = self.ai_base_url.strip()
        if self.ai_base_url and not re.match(r"https?://[^\s/]+", self.ai_base_url):
            raise ValueError("The address of the server starts with https://")
        if self.ai_provider != "ollama" and not self.ai_max_token_rate:
            raise ValueError("Enter the price for a million tokens, so that the spending limit holds")
        return self


class GitHubInput(KeyInput):
    # owner/name, separated by commas. BugPilot writes to no other repository.
    github_repositories: str = Field(min_length=3, max_length=2000)

    @field_validator("github_repositories")
    @classmethod
    def names(cls, value: str) -> str:
        names = [name.strip() for name in value.split(",") if name.strip()]
        for name in names:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name):
                raise ValueError(f"Write repositories as owner/name, not {name[:60]}")
        return ",".join(dict.fromkeys(names))


class QdrantInput(KeyInput):
    pass


def _seal(settings: Settings, name: str, key: str) -> str:
    # With the name, so that a key which is moved to another row does not reach another service.
    text = json.dumps({"for": name, "key": key})
    return state_cipher(settings).encrypt(text.encode()).decode()


def _open(settings: Settings, row: Connection) -> str:
    """Empty when there is no key, or when it was encrypted with another key than today's."""
    if not row.secret:
        return ""
    try:
        opened = json.loads(state_cipher(settings).decrypt(row.secret.encode()))
    except (InvalidToken, ValueError):
        return ""
    return opened["key"] if opened["for"] == row.name else ""


def save(session: Session, settings: Settings, name: Name, body: KeyInput, by: str) -> Connection:
    """Raises ValueError with a sentence for the person who asked."""
    row = session.get(Connection, name) or Connection(name=name, options={})
    options = body.options()
    places = ("ai_provider", "ai_base_url")
    if row.secret and not body.key and any(row.options.get(k) != options.get(k) for k in places):
        # Otherwise the saved key would be sent to a server that it does not belong to.
        raise ValueError("Enter the key again, because it is for another provider or server")
    if body.key:
        row.secret, row.hint = _seal(settings, name, body.key), body.key[-4:]
    row.options, row.updated_by, row.updated_at = options, by, now()
    session.add(row)
    session.flush()
    return row


def apply(store: Store, settings: Settings) -> Settings:
    """The settings together with what people saved. Asked for each use, so a change counts at once."""
    with store.session() as session:
        rows = list(session.scalars(select(Connection)))
    changes: dict = {}
    for row in rows:
        changes |= row.options
        changes[SECRETS[row.name]] = _open(settings, row)
    if changes.get("ai_max_token_rate") is not None:
        changes["ai_max_token_rate"] = Decimal(changes["ai_max_token_rate"])
    return settings.model_copy(update=changes) if changes else settings


def saved_settings() -> Settings:
    """For scripts, which have no store of their own."""
    settings = Settings()
    store = Store(settings.database_url)
    try:
        return apply(store, settings)
    finally:
        store.engine.dispose()


def describe(session: Session, settings: Settings) -> dict[str, dict]:
    """What is saved, without any key."""
    return {row.name: {
        "options": row.options, "hint": row.hint, "updated_by": row.updated_by,
        "updated_at": row.updated_at,
        # Saved, but encrypted with a key that is no longer there.
        "unreadable": bool(row.secret) and not _open(settings, row),
    } for row in session.scalars(select(Connection))}
