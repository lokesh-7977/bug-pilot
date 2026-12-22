"""The keys for AI, GitHub and Qdrant. They go in here and never come out again."""
from datetime import datetime
from typing import Any

from bugpilot_core import connections
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import Connection
from fastapi import APIRouter, HTTPException

from bugpilot_api import main as api
from bugpilot_api.accounts import OperatorInPerson
from bugpilot_api.main import Operator

router = APIRouter()


class ConnectionView(StrictModel):
    options: dict[str, Any]
    # The last four characters of the key. Empty when there is none.
    hint: str
    # The key was encrypted with another SESSION_STATE_ENCRYPTION_KEY. Enter it again.
    unreadable: bool
    updated_by: str
    updated_at: datetime


class Connections(StrictModel):
    ai: ConnectionView | None = None
    github: ConnectionView | None = None
    qdrant: ConnectionView | None = None
    # Without the encryption key of the installation, nothing can be saved.
    can_save: bool


def current() -> dict:
    with api.store.session() as session:
        return connections.describe(session, api.settings) | {
            "can_save": bool(api.settings.session_state_encryption_key)}


def store(name: connections.Name, body: connections.KeyInput, who: api.Principal) -> dict:
    try:
        with api.store.session.begin() as session:
            connections.save(session, api.settings, name, body, who.name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    api.store.audit(who.actor, "connection.save", name)
    return current()


@router.get("/connections", response_model=Connections)
def saved_connections(_: Operator):
    return current()


@router.put("/connections/ai", response_model=Connections)
def connect_ai(body: connections.AiInput, who: OperatorInPerson):
    return store("ai", body, who)


@router.put("/connections/github", response_model=Connections)
def connect_github(body: connections.GitHubInput, who: OperatorInPerson):
    return store("github", body, who)


@router.put("/connections/qdrant", response_model=Connections)
def connect_qdrant(body: connections.QdrantInput, who: OperatorInPerson):
    return store("qdrant", body, who)


@router.delete("/connections/{name}", response_model=Connections)
def disconnect(name: connections.Name, who: OperatorInPerson):
    with api.store.session.begin() as session:
        row = session.get(Connection, name)
        if row is None:
            raise HTTPException(404, "Nothing is saved for this service")
        session.delete(row)
    api.store.audit(who.actor, "connection.delete", name)
    return current()
