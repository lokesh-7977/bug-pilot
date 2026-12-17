"""Where saved tests run: addresses, variables and encrypted secrets."""
import base64
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlsplit
from uuid import uuid4

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from bugpilot_core.cases import EnvironmentInput, Hooks, InboxInput, Login
from bugpilot_core.config import Settings
from bugpilot_core.database import Environment, Project
from bugpilot_core.security import check_url, origin, redact_text
from bugpilot_core.sessions import state_cipher

NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,59}$")
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
SENSITIVE_KEY = re.compile(
    r"(?i)pass(word|wd|phrase)|token|secret|authorization|cookie|api[_-]?key|otp|cvv|card_?number"
)
REDACTED = "[REDACTED]"


class MissingVariable(ValueError):
    def __init__(self, name: str):
        super().__init__(f"Set a value for {name} in the environment")


class UnknownLogin(ValueError):
    """The test asks for a login that cannot be used here."""


@dataclass
class Scope:
    """Everything a test needs to know about the place it runs in."""
    id: str | None
    name: str
    kind: str
    base_url: str
    api_url: str
    allow_writes: bool
    variables: dict[str, str] = field(default_factory=dict)
    secrets: dict[str, str] = field(default_factory=dict)
    hooks: Hooks = field(default_factory=Hooks)
    inbox: InboxInput = field(default_factory=InboxInput)
    logins: list[Login] = field(default_factory=list)
    # Values that appeared during the run and must not be kept, such as one-time codes.
    hidden: set[str] = field(default_factory=set)

    def login(self, name: str) -> Login:
        for item in self.logins:
            if item.name == name:
                return item
        raise UnknownLogin(f"This environment has no login called {name}")

    def headers(self, login: Login) -> dict[str, str]:
        """What a login adds to requests. Only for logins that are sent as a header."""
        if login.kind not in {"header", "basic"}:
            return {}
        if login.secret not in self.secrets:
            raise MissingVariable(login.secret)
        secret = self.secrets[login.secret]
        if login.kind == "header":
            return {login.header: f"{login.prefix}{secret}"}
        encoded = base64.b64encode(f"{login.username}:{secret}".encode()).decode()
        self.hidden.add(encoded)
        return {"Authorization": f"Basic {encoded}"}

    def values(self) -> dict[str, str]:
        """Variables for one test, including fresh made-up values."""
        unique = uuid4().hex[:10]
        return {
            "unique": unique, "uuid": str(uuid4()), "timestamp": str(int(time.time())),
            "email": f"bugpilot+{unique}@example.com", **self.variables, **self.secrets,
        }

    def redact(self, value: Any) -> Any:
        """Remove saved secrets and anything stored under a sensitive name."""
        if isinstance(value, dict):
            return {key: REDACTED if SENSITIVE_KEY.search(str(key)) and item not in (None, "")
                    else self.redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.redact(item) for item in value]
        if isinstance(value, str):
            for secret in (*self.secrets.values(), *self.hidden):
                if len(secret) >= 4:
                    value = value.replace(secret, REDACTED)
            return redact_text(value, 4000)
        return value


def fill(value: Any, values: dict[str, str], escape: bool = False) -> Any:
    """Replace every {{name}}. A missing value stops the test instead of sending the braces."""
    if isinstance(value, dict):
        return {key: fill(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [fill(item, values) for item in value]
    if not isinstance(value, str):
        return value

    def found(match: re.Match[str]) -> str:
        if match[1] not in values:
            raise MissingVariable(match[1])
        return quote(values[match[1]], safe="") if escape else values[match[1]]

    return PLACEHOLDER.sub(found, value)


def relative(url: str) -> str:
    """A path that works on every environment of the project."""
    parsed = urlsplit(url)
    return (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")


def without_origin(text: str) -> str:
    return re.sub(r"https?://[^/\s]+", "", text)


def join(base: str, path: str) -> str:
    return base.rstrip("/") + path


def site_root(url: str) -> str:
    """The address without its path: saved tests contain the whole path themselves."""
    origin(url)
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def save(
    session: Session, settings: Settings, project: Project, body: EnvironmentInput,
    row: Environment | None = None,
) -> Environment:
    for url in (body.base_url, body.api_url):
        if url:
            check_url(url, settings)
    if body.inbox.kind != "none":
        check_url(body.inbox.url, settings)
    for login in body.logins:
        if login.secret and login.secret not in body.secrets:
            raise ValueError(f"The login {login.name} uses the secret {login.secret}. Add it first")
    for name in [*body.variables, *body.secrets]:
        if not NAME.match(name):
            raise ValueError(f"{name} is not a valid name. Use letters, digits and underscores")
    current = secrets_of(settings, row) if row else {}
    kept = {name: current.get(name, "") if value is None else value
            for name, value in body.secrets.items()}
    row = row or Environment(project_id=project.id)
    row.name, row.kind, row.allow_writes = body.name, body.kind, body.allow_writes
    row.restricted = body.restricted
    row.base_url, row.api_url = body.base_url, body.api_url or None
    row.variables = body.variables
    row.hooks, row.inbox = body.hooks.model_dump(), body.inbox.model_dump()
    row.logins = [login.model_dump() for login in body.logins]
    row.secret_names = sorted(kept)
    row.secrets = (
        state_cipher(settings).encrypt(json.dumps(kept).encode()).decode() if kept else None
    )
    session.add(row)
    session.flush()
    return row


def secrets_of(settings: Settings, row: Environment) -> dict[str, str]:
    if not row.secrets:
        return {}
    try:
        return json.loads(state_cipher(settings).decrypt(row.secrets.encode()))
    except InvalidToken as exc:
        raise ValueError(
            "The saved secrets of this environment cannot be read with the current encryption key"
        ) from exc


def scope(
    session: Session, settings: Settings, project: Project, environment_id: str | None,
) -> Scope:
    if environment_id is None:
        root = site_root(project.url)
        return Scope(None, "Project address", "development", root, root, True)
    row = session.get(Environment, environment_id)
    if row is None or row.project_id != project.id:
        raise LookupError("Environment not found")
    base = site_root(row.base_url)
    return Scope(row.id, row.name, row.kind, base, (row.api_url or base).rstrip("/"),
                 row.allow_writes, dict(row.variables), secrets_of(settings, row),
                 Hooks.model_validate(row.hooks or {}), InboxInput.model_validate(row.inbox or {}),
                 [Login.model_validate(item) for item in row.logins or []])
