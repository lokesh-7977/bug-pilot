"""Stored navigation memory: places, the ways between them, and which of them were tested.

The tables hold the present knowledge of a project. What each run did, step by step, stays in its
events, so old evidence is never changed by newer runs."""
from collections import Counter
from typing import Any, Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    Event,
    NavMove,
    NavPlace,
    Project,
    Run,
    SourceSnapshot,
    Store,
    WorkflowRecord,
    now,
)
from bugpilot_core.environments import site_root
from bugpilot_core.navigation import Move, NavigationMemory, Place, Scope, route_of

KIND = "navigation"
# Workflows that really tried something on their page. A skipped one has not tested it.
TESTED = {"completed", "completed_with_findings", "partial"}


def scope_of(session: Session, project: Project, signed_in: bool) -> Scope:
    revision = session.scalar(select(SourceSnapshot.revision).where(
        SourceSnapshot.project_id == project.id).order_by(SourceSnapshot.created_at.desc()).limit(1))
    return Scope(environment=site_root(project.url), role="signed in" if signed_in else "visitor",
                 version=revision or "")


def load(store: Store, project_id: str, signed_in: bool) -> NavigationMemory:
    with store.session() as session:
        scope = scope_of(session, session.get_one(Project, project_id), signed_in)
        return NavigationMemory.load(
            scope, [row.data for row in _rows(session, NavPlace, project_id, scope.key)],
            [row.data for row in _rows(session, NavMove, project_id, scope.key)])


def _rows(session: Session, table: Any, project_id: str, scope_key: str | None = None):
    query = select(table).where(table.project_id == project_id)
    if scope_key:
        query = query.where(table.scope_key == scope_key)
    return session.scalars(query.order_by(table.first_seen, table.key))


def record_in(session: Session, run: Run, payload: dict) -> None:
    """Keep what a run learned. The event only holds its steps, which is what people read."""
    scope = Scope.model_validate(payload["scope"])
    for table, items in ((NavPlace, payload["places"]), (NavMove, payload["moves"])):
        known = {row.key: row for row in session.scalars(select(table).where(
            table.project_id == run.project_id, table.scope_key == scope.key,
            table.key.in_([item["key"] for item in items])))}
        for item in items:
            row = known.get(item["key"])
            if row is None:
                row = table(project_id=run.project_id, scope_key=scope.key, key=item["key"],
                            scope=scope.model_dump(), first_run_id=run.id, first_seen=now())
                session.add(row)
            row.status, row.data = item["status"], item
            row.last_run_id, row.last_seen = run.id, now()
    event = {"workflow": payload.get("workflow"), "travel": payload.get("travel"),
             "trail": payload["trail"], "role": scope.role,
             "places": len(payload["places"]), "moves": len(payload["moves"])}
    session.add(Event(run_id=run.id, kind=KIND, payload=event))


def forget(session: Session, project_id: str) -> int:
    """Start again from nothing. The steps of earlier runs stay in their events."""
    count = 0
    for table in (NavMove, NavPlace):
        rows = session.scalars(delete(table).where(
            table.project_id == project_id).returning(table.id)).all()
        count += len(rows)
    return count


class PlaceView(StrictModel):
    key: str
    role: str
    route: str
    url: str
    title: str
    heading: str
    # Opened on the page: names of dialogs, and the step of a form.
    opened: list[str]
    tabs: list[str]
    status: Literal["discovered", "visited", "blocked", "stale"]
    # A test was executed on this page. Opening a page is not a test.
    tested: bool
    workflows: list[str]
    controls: int
    visits: int
    version: str
    last_run_id: str


class MoveView(StrictModel):
    key: str
    role: str
    source: str
    target: str | None
    # A screen that is known already, when nobody followed this way yet. Only a guess.
    expects: str | None
    action: Literal["open_address", "open_link", "open_control", "enter"]
    name: str
    expected: str
    effect: Literal["read", "write", "unknown"]
    status: Literal["pending", "validated", "failed", "stale", "blocked", "excluded"]
    reason: str
    replayable: bool
    successes: int
    failures: int
    duration_ms: int


class NavigationView(StrictModel):
    places: list[PlaceView]
    moves: list[MoveView]
    # Counts with one meaning each, because seen, opened and tested are three different things.
    counts: dict[str, int]
    roles: list[str]
    versions: list[str]


def view(session: Session, project: Project) -> NavigationView:
    tested: dict[str, list[str]] = {}
    for name, url in session.execute(select(WorkflowRecord.name, WorkflowRecord.page_url).where(
            WorkflowRecord.project_id == project.id, WorkflowRecord.status.in_(TESTED),
            WorkflowRecord.kind.in_(["form", "search"])).order_by(WorkflowRecord.created_at.desc())):
        names = tested.setdefault(route_of(url), [])
        if name.removesuffix(", remaining tests") not in names:
            names.append(name.removesuffix(", remaining tests"))
    places, moves = [], []
    plain_places: dict[tuple[str, str], str] = {}
    for row in _rows(session, NavPlace, project.id):
        place = Place.model_validate(row.data)
        plain = not place.dialogs and not place.step
        names = tested.get(place.route, []) if plain else []
        if plain:
            plain_places.setdefault((row.scope_key, place.route), f"{row.scope_key}:{place.key}")
        places.append(PlaceView(
            key=f"{row.scope_key}:{place.key}", role=row.scope["role"], route=place.route,
            url=place.url, title=place.title, heading=place.heading,
            opened=[*place.dialogs, *([place.step] if place.step else [])], tabs=place.tabs,
            status=place.status, tested=bool(names), workflows=names[:10],
            controls=len(place.controls), visits=place.visits, version=place.version,
            last_run_id=row.last_run_id))
    for row in _rows(session, NavMove, project.id):
        move = Move.model_validate(row.data)
        moves.append(MoveView(
            key=f"{row.scope_key}:{move.key}", role=row.scope["role"],
            source=f"{row.scope_key}:{move.source}",
            target=f"{row.scope_key}:{move.target}" if move.target else None,
            expects=None if move.target or not move.expected or move.status == "excluded"
            else plain_places.get((row.scope_key, route_of(move.expected))),
            action=move.action, name=move.name, expected=move.expected, effect=move.effect,
            status=move.status, reason=move.reason, replayable=move.replayable,
            successes=move.successes, failures=move.failures, duration_ms=move.duration_ms))
    states = Counter(move.status for move in moves)
    return NavigationView(
        places=places, moves=moves, roles=sorted({place.role for place in places}),
        versions=sorted({place.version for place in places if place.version}),
        counts={"places": len(places), "tested": sum(place.tested for place in places),
                "stale_places": sum(place.status == "stale" for place in places),
                **{f"moves_{name}": states[name] for name in (
                    "validated", "pending", "failed", "stale", "blocked", "excluded")}})


class StepView(StrictModel):
    id: str
    run_id: str
    at: str
    workflow: str | None
    source: str
    action: str
    name: str
    target: str
    result: Literal["reached", "failed"]
    reason: str
    duration_ms: int
    replayable: bool


def history(
    session: Session, project_id: str, run_id: str | None, before: int | None, limit: int,
) -> list[StepView]:
    """What was done step by step, newest first. `before` is the number of an event."""
    query = select(Event).join(Run).where(Run.project_id == project_id, Event.kind == KIND)
    if run_id:
        query = query.where(Event.run_id == run_id)
    if before:
        query = query.where(Event.id < before)
    steps: list[StepView] = []
    for event in session.scalars(query.order_by(Event.id.desc()).limit(200)):
        for number, step in reversed(list(enumerate(event.payload["trail"]))):
            steps.append(StepView(
                id=f"{event.id}-{number}", run_id=event.run_id, at=event.created_at.isoformat(),
                workflow=event.payload.get("workflow"), source=step["source"],
                action=step["action"], name=step["name"], target=step["target"],
                result=step["result"], reason=step["reason"], duration_ms=step["duration_ms"],
                replayable=step["replayable"]))
        if len(steps) >= limit:
            break
    return steps
