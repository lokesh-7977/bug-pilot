"""Stored product knowledge: claims with their versions, and the corrections that people made.

The claims are derived again whenever one of their sources changed. A correction of a person stays,
and when the claim under it changes afterwards, both are shown instead of one being dropped."""
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bugpilot_core import app_map
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    ApiContract,
    Case,
    Environment,
    Event,
    Execution,
    KnowledgeChunk,
    NavMove,
    NavPlace,
    ProductFact,
    Project,
    Requirement,
    Run,
    SourceSnapshot,
    WorkflowRecord,
    now,
)
from bugpilot_core.navigation import route_of
from bugpilot_core.navigation_store import TESTED
from bugpilot_core.openapi import base_path, operations
from bugpilot_core.product import (
    Fact,
    Kind,
    Known,
    Link,
    Source,
    Status,
    derive,
    other_site,
    words_of,
)
from bugpilot_core.reliability import digest

# Raised when the rules of derivation change, so that stored claims are derived again.
REVISION = 1
MAX_VERSIONS = 20
RUNS_READ = 5
# What a person may add. The other kinds only make sense with evidence.
ADDED_BY_PEOPLE: tuple[Kind, ...] = ("purpose", "persona", "role", "feature", "entity", "rule")


def latest_contracts(session: Session, project_id: str) -> list[ApiContract]:
    latest: dict[str, ApiContract] = {}
    for contract in session.scalars(select(ApiContract).where(
            ApiContract.project_id == project_id).order_by(ApiContract.version)):
        latest[contract.name] = contract
    return list(latest.values())


def fingerprint(session: Session, project: Project) -> str:
    """Changes whenever something changes that claims are derived from."""
    def about(table: Any, *values: Any) -> list:
        return list(session.execute(select(func.count(), *values).select_from(table).where(
            table.project_id == project.id)).one())

    return digest([
        REVISION, project.url, project.map_edits,
        about(Requirement, func.max(Requirement.updated_at), func.sum(Requirement.version)),
        sorted(f"{one.status}{one.feature}" for one in session.scalars(
            select(Requirement).where(Requirement.project_id == project.id))),
        about(ApiContract, func.max(ApiContract.created_at)),
        about(SourceSnapshot, func.max(SourceSnapshot.created_at)),
        sorted(session.scalars(select(KnowledgeChunk.content_hash).where(
            KnowledgeChunk.project_id == project.id, KnowledgeChunk.kind == "document"))),
        about(NavPlace, func.max(NavPlace.last_seen)), about(NavMove, func.max(NavMove.last_seen)),
        about(Case, func.max(Case.updated_at)),
        session.scalar(select(func.max(Execution.created_at)).join(Run).where(
            Run.project_id == project.id)),
        about(WorkflowRecord, func.max(WorkflowRecord.finished_at)),
        [(row.name, [login.get("name") for login in row.logins or []]) for row in session.scalars(
            select(Environment).where(Environment.project_id == project.id).order_by(Environment.id))],
        session.scalar(select(func.max(Event.id)).join(Run).where(
            Run.project_id == project.id, Event.kind.in_(["discovery", "completed"]))),
    ])


def collect(session: Session, project: Project) -> Known:
    mine = project.id
    forms: list[dict] = []
    runs = [run for run in session.scalars(select(Run).where(Run.project_id == mine)
                                           .order_by(Run.created_at.desc()).limit(RUNS_READ * 5))
            if run.request.get("kind") is None][:RUNS_READ]
    for run in runs:  # Newest first. Its fields win over those of older runs.
        seen = (run.report or {}).get("forms")
        if not seen:
            payload = session.scalar(select(Event.payload).where(
                Event.run_id == run.id, Event.kind == "discovery").order_by(Event.id.desc()).limit(1))
            seen = (payload or {}).get("forms") or []
        forms += [{**form, "run_id": run.id} for form in seen]

    texts: dict[str, list[str]] = {}
    for chunk in session.scalars(select(KnowledgeChunk).where(
            KnowledgeChunk.project_id == mine, KnowledgeChunk.kind == "document")
            .order_by(KnowledgeChunk.source, KnowledgeChunk.ordinal)):
        texts.setdefault(chunk.source, []).append(chunk.content)

    records = list(session.scalars(select(WorkflowRecord).where(
        WorkflowRecord.project_id == mine, WorkflowRecord.kind.in_(["form", "search"]))
        .order_by(WorkflowRecord.created_at.desc()).limit(400)))
    tested = {route_of(record.page_url) for record in records if record.status in TESTED}
    screens = [{"route": place.data["route"], "role": place.scope["role"],
                "tested": place.data["route"] in tested}
               for place in session.scalars(select(NavPlace).where(
                   NavPlace.project_id == mine, NavPlace.status == "visited"))]
    others: dict[str, dict] = {}
    for move in session.scalars(select(NavMove).where(
            NavMove.project_id == mine, NavMove.status == "excluded")):
        if host := other_site(move.data.get("expected") or "", project.url):
            others.setdefault(host, {"host": host, "run_id": move.last_run_id})

    built = app_map.build(session, project)
    return Known(
        requirements=[{
            "key": row.key, "title": row.title, "text": row.text, "feature": row.feature,
            "status": row.status, "version": row.version, "source": row.source, "line": row.line,
        } for row in session.scalars(select(Requirement).where(Requirement.project_id == mine)
                                     .order_by(Requirement.number))],
        documents=[{"source": source, "text": "\n\n".join(parts)} for source, parts in texts.items()],
        forms=forms,
        contracts=[{
            "name": row.name, "version": row.version, "operations": [
                {**item, "path": base_path(row.document) + item["path"]}
                for item in operations(row.document)],
        } for row in latest_contracts(session, mine)],
        parts=[item.model_dump() for item in built.items],
        logins=[{"name": login["name"], "environment": row.name} for row in session.scalars(
            select(Environment).where(Environment.project_id == mine)) for login in row.logins or []],
        screens=screens, other_sites=list(others.values()),
        workflows=[{
            "name": row.name, "kind": row.kind, "page_url": row.page_url, "status": row.status,
            "run_id": row.run_id, "depends_on": row.data.get("depends_on") or [],
        } for row in records],
        has_code=session.scalar(select(SourceSnapshot.id).where(
            SourceSnapshot.project_id == mine).limit(1)) is not None,
        untested_requirements=built.untested_requirements,
    )


def _content(fact: Fact) -> dict:
    return fact.model_dump(include={"name", "status", "confidence", "data", "links", "sources"})


def _basis(content: dict) -> str:
    """Changes when the claim changes. The run that saw it last, and any order, do not matter."""
    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return {name: plain(item) for name, item in value.items() if name != "run_id"}
        if isinstance(value, list):
            return sorted((plain(item) for item in value), key=digest)
        return value

    return digest(plain(content))


def _new_version(row: ProductFact, actor: str, reason: str) -> None:
    row.history = [*row.history, {
        "version": row.version, "name": row.name, "status": row.status, "data": row.data,
        "sources": row.sources, "until": now().isoformat(), "actor": actor, "reason": reason,
    }][-MAX_VERSIONS:]
    row.version += 1
    row.updated_at = now()


def refresh(session: Session, project: Project) -> bool:
    """Derive all claims again when a source changed. True when that was needed."""
    print_ = fingerprint(session, project)
    if project.product_state == print_:
        return False
    # Two people may open the page at the same time.
    session.refresh(project, with_for_update=True)
    if project.product_state == print_:
        return False
    rows = {(row.kind, row.key): row for row in session.scalars(
        select(ProductFact).where(ProductFact.project_id == project.id))}
    for fact in derive(collect(session, project)):
        row = rows.pop((fact.kind, fact.key), None)
        content = _content(fact)
        basis = _basis(content)
        if row is None:
            session.add(ProductFact(
                project_id=project.id, kind=fact.kind, key=fact.key, basis=basis, counts=fact.counts,
                origin="derived", **content))
            continue
        row.counts, row.seen_at = fact.counts, now()
        if row.basis == basis:
            row.sources = content["sources"]
            continue
        typed_in = row.origin == "person"
        _new_version(row, "BugPilot", "A source says it too" if typed_in else
                     "Its sources changed" if row.basis else "It was seen again")
        row.basis, row.origin = basis, "derived"
        for name in ("data", "links", "confidence"):
            setattr(row, name, content[name])
        row.sources = [*(row.sources if typed_in else []), *content["sources"]]
        if row.correction is None:
            row.name, row.status = content["name"], content["status"]
        elif not typed_in:
            # What the person said stays, and the doubt is shown instead of being settled silently.
            row.correction, row.status = {**row.correction, "outdated": True}, "disputed"
    for row in rows.values():
        if row.origin == "derived" and row.status != "stale":
            _new_version(row, "BugPilot", "No source says it any more")
            row.status, row.basis = "stale", ""
    project.product_state = print_
    session.flush()
    return True


# What people read and change

class FactView(StrictModel):
    id: str
    kind: Kind
    key: str
    name: str
    status: Status
    confidence: float
    sources: list[Source]
    data: dict[str, Any]
    counts: dict[str, Any]
    links: list[Link]
    version: int
    # derived: from sources. person: typed in.
    origin: str
    note: str
    corrected_by: str | None
    # The claim changed after somebody corrected it.
    outdated_correction: bool
    hidden: bool
    updated_at: str


class VersionView(StrictModel):
    version: int
    name: str
    status: Status
    until: str
    actor: str
    reason: str


class FactDetail(FactView):
    history: list[VersionView]


class SourceView(StrictModel):
    type: str
    name: str
    version: str
    at: str | None
    claims: int


class ProductView(StrictModel):
    facts: list[FactView]
    sources: list[SourceView]


def shown(row: ProductFact) -> FactView:
    correction = row.correction or {}
    return FactView(
        id=row.id, kind=row.kind, key=row.key, name=row.name, status=row.status,  # type: ignore[arg-type]
        confidence=row.confidence, sources=[Source.model_validate(item) for item in row.sources],
        data=row.data, counts=row.counts, links=[Link.model_validate(item) for item in row.links],
        version=row.version, origin=row.origin, note=correction.get("note", ""),
        corrected_by=correction.get("actor"), outdated_correction=bool(correction.get("outdated")),
        hidden=row.hidden, updated_at=row.updated_at.isoformat())


def detail(row: ProductFact) -> FactDetail:
    return FactDetail(**shown(row).model_dump(), history=[
        VersionView(**{name: item[name] for name in VersionView.model_fields})
        for item in reversed(row.history)])


def view(session: Session, project: Project, hidden: bool = False) -> ProductView:
    rows = list(session.scalars(select(ProductFact).where(ProductFact.project_id == project.id)
                                .order_by(ProductFact.kind, ProductFact.name)))
    facts = [shown(row) for row in rows if hidden or not row.hidden]
    return ProductView(facts=facts, sources=_sources(session, project, facts))


def _sources(session: Session, project: Project, facts: Sequence[FactView]) -> list[SourceView]:
    def claims(kind: str, start: str) -> int:
        return sum(any(item.type == kind and item.ref.startswith(start) for item in fact.sources)
                   for fact in facts)

    found = []
    for name, version, at in session.execute(select(
            Requirement.source, func.max(Requirement.version), func.max(Requirement.updated_at)).where(
            Requirement.project_id == project.id).group_by(Requirement.source)):
        found.append(SourceView(
            type="requirement", name=name or "Typed in", version=str(version),
            at=at.isoformat(), claims=sum(any(
                item.type == "requirement" and (f", {name}" in item.ref if name else "," not in item.ref)
                for item in fact.sources) for fact in facts)))
    for (name,) in session.execute(select(KnowledgeChunk.source).where(
            KnowledgeChunk.project_id == project.id, KnowledgeChunk.kind == "document").distinct().order_by(KnowledgeChunk.source)):
        found.append(SourceView(type="document", name=name, version="", at=None,
                                claims=claims("document", name)))
    for contract in latest_contracts(session, project.id):
        found.append(SourceView(
            type="specification", name=contract.name, version=str(contract.version),
            at=contract.created_at.isoformat(), claims=claims("specification", contract.name)))
    snapshot = session.scalar(select(SourceSnapshot).where(
        SourceSnapshot.project_id == project.id).order_by(SourceSnapshot.created_at.desc()).limit(1))
    if snapshot:
        found.append(SourceView(type="code", name=snapshot.name, version=snapshot.revision[:40],
                                at=snapshot.created_at.isoformat(), claims=claims("code", "")))
    run = session.scalar(select(Run).join(Event).where(
        Run.project_id == project.id, Event.kind == "discovery").order_by(Run.created_at.desc()).limit(1))
    if run:
        found.append(SourceView(type="observed", name="The running application", version="",
                                at=run.created_at.isoformat(), claims=claims("observed", "")))
    return found


class Correction(StrictModel):
    name: str | None = None
    # A person can confirm a claim, doubt it, or say that it is not true any more.
    status: Status | None = None
    note: str | None = None
    hidden: bool | None = None


def correct(row: ProductFact, change: Correction, actor: str) -> None:
    _new_version(row, actor, "Corrected")
    if change.name:
        row.name = change.name
    if change.status:
        row.status = change.status
    if change.hidden is not None:
        row.hidden = change.hidden
    note = change.note if change.note is not None else (row.correction or {}).get("note", "")
    # It is compared with what is known now, so it is not outdated any more.
    row.correction = {"actor": actor, "at": now().isoformat(), "note": note}


def add(session: Session, project_id: str, kind: Kind, name: str, note: str, actor: str) -> ProductFact:
    """A claim that a person makes. It is approved, because a person is the authority here."""
    key = "purpose" if kind == "purpose" else words_of(name) or digest(name)
    row = session.scalar(select(ProductFact).where(
        ProductFact.project_id == project_id, ProductFact.kind == kind, ProductFact.key == key))
    if row:
        correct(row, Correction(name=name, status="approved", note=note, hidden=False), actor)
        return row
    row = ProductFact(
        project_id=project_id, kind=kind, key=key, name=name, status="approved", confidence=1,
        sources=[Source(type="person", ref=actor).model_dump()], data={}, counts={}, links=[],
        origin="person", basis="", correction={"actor": actor, "at": now().isoformat(), "note": note})
    session.add(row)
    session.flush()
    return row
