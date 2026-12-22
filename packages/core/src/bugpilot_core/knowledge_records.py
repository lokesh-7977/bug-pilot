"""Turns what is known from tables into records that can be found: requirements, API operations,
code, screens, findings and confirmed facts. Each record is one coherent thing with its exact name.

Texts pass through the same redaction as reports, and a rejected requirement is never indexed."""
from sqlalchemy import select

from bugpilot_core.database import (
    FindingRecord,
    KnowledgeChunk,
    NavMove,
    NavPlace,
    ProductFact,
    Requirement,
    SourceSnapshot,
    Store,
)
from bugpilot_core.knowledge import DOCUMENT, chunk, index_records, reindex_documents
from bugpilot_core.limits import of_schema
from bugpilot_core.openapi import base_path, operations
from bugpilot_core.product import spoken
from bugpilot_core.product_store import latest_contracts
from bugpilot_core.security import hide_secrets

MAX_RECORDS = 3_000
MAX_TEXT = 1_800


def operation_text(item: dict) -> str:
    """One API operation with its parameters, its body and its answers."""
    lines = [item["summary"] or item["id"]]
    if item["tag"]:
        lines.append(f"Group: {item['tag']}")
    for one in item["parameters"][:20]:
        lines.append(f"Parameter {one.get('name')} in {one.get('in')}"
                     f"{', required' if one.get('required') else ''}")
    body = item.get("body") or {}
    for name, schema in list((body.get("properties") or {}).items())[:40]:
        if isinstance(schema, dict):
            needed = name in (body.get("required") or [])
            said = ", ".join(part for part in (
                str(schema.get("type") or "value"), "required" if needed else "",
                spoken(of_schema(schema, needed)),
                f"one of {', '.join(map(str, schema['enum'][:10]))}" if schema.get("enum") else "") if part)
            lines.append(f"Field {name}: {said}")
    lines.append(f"Answers: {', '.join(item['responses']) or 'not described'}")
    if item["secured"]:
        lines.append("Needs a login")
    return "\n".join(lines)


def records(store: Store, project_id: str) -> list[KnowledgeChunk]:
    made: list[KnowledgeChunk] = []

    def put(kind: str, ref: str, text: str, title: str = "", version: str = "", source: str = "",
            line: int | None = None) -> None:
        if len(made) < MAX_RECORDS and text.strip():
            made.append(chunk(
                project_id, f"{source or kind}#{ref}"[:500], 0, hide_secrets(text)[:MAX_TEXT], kind=kind,
                ref=ref[:300], title=title[:300], version=version[:100], line_start=line, line_end=line))

    with store.session() as session:
        mine = project_id
        for row in session.scalars(select(Requirement).where(
                Requirement.project_id == mine, Requirement.status.in_(["accepted", "proposed"]))
                .order_by(Requirement.number)):
            state = "Accepted requirement" if row.status == "accepted" else "Proposed, not accepted yet"
            put("requirement", row.key, f"{state}. {row.text}", title=row.feature,
                version=str(row.version), source=row.source, line=row.line)
        for contract in latest_contracts(session, mine):
            prefix = base_path(contract.document)
            for item in operations(contract.document):
                put("api", f"{item['method']} {prefix}{item['path']}", operation_text(item),
                    title=item["tag"], version=str(contract.version), source=contract.name)
        snapshot = session.scalar(select(SourceSnapshot).where(
            SourceSnapshot.project_id == mine).order_by(SourceSnapshot.created_at.desc()).limit(1))
        for route in snapshot.analysis["routes"] if snapshot else []:
            what = "Page" if route["kind"] == "page" else f"Endpoint {route['method']}"
            name = route["path"] if route["kind"] == "page" else f"{route['method']} {route['path']}"
            put("code", name, f"{what} {route['path']}, defined in {route['file']} line {route['line']}",
                version=snapshot.revision if snapshot else "", source=route["file"], line=route["line"])
        ways: dict[tuple[str, str], list[str]] = {}
        for move in session.scalars(select(NavMove).where(
                NavMove.project_id == mine, NavMove.status == "validated").order_by(NavMove.key)):
            if move.data["name"]:
                ways.setdefault((move.scope_key, move.data["source"]), []).append(move.data["name"])
        for place in session.scalars(select(NavPlace).where(
                NavPlace.project_id == mine, NavPlace.status == "visited").order_by(NavPlace.key)):
            data = place.data
            opened = " › ".join([*data["dialogs"], *([data["step"]] if data["step"] else [])])
            controls = ", ".join(name for role, name in data["controls"] if name)
            put("screen", data["route"], "\n".join(part for part in (
                f"Screen {data['route']}{f', with {opened} open' if opened else ''}",
                ". ".join(f"{what}: {data[what.lower()]}" for what in ("Title", "Heading")
                          if data[what.lower()]),
                f"Controls: {controls}" if controls else "",
                f"Leads on with: {', '.join(ways.get((place.scope_key, place.key), [])[:20])}"
                if (place.scope_key, place.key) in ways else "") if part),
                title=opened, version=data["version"], source=f"screen {place.scope_key} {place.key}")
        for finding in session.scalars(select(FindingRecord).where(
                FindingRecord.project_id == mine).order_by(FindingRecord.first_seen)):
            data = finding.data
            put("finding", finding.id, "\n".join(part for part in (
                f"Finding, {finding.status}: {finding.title}", str(data.get("page_url") or ""),
                f"Expected: {data.get('expected')}" if data.get("expected") else "",
                f"Seen: {data.get('actual')}" if data.get("actual") else "") if part),
                title=finding.category.replace("_", " "))
        for fact in session.scalars(select(ProductFact).where(
                ProductFact.project_id == mine, ProductFact.hidden.is_(False),
                ProductFact.kind.in_(["purpose", "persona", "role", "entity", "conflict"]),
                ProductFact.status != "stale").order_by(ProductFact.kind, ProductFact.key)):
            note = (fact.correction or {}).get("note")
            fields = ", ".join(item["name"] for item in fact.data.get("fields", []))
            goals = "; ".join(fact.data.get("goals", []))
            sides = "; ".join(f"{side['says']} says {side['value']}" for side in fact.data.get("sides", []))
            put("fact", f"{fact.kind} {fact.name}"[:300], ". ".join(part for part in (
                f"{fact.kind.capitalize()}, {fact.status}: {fact.name}",
                f"Fields: {fields}" if fields else "", f"Goals: {goals}" if goals else "",
                sides, f"Note: {note}" if note else "") if part), version=str(fact.version))
    # Two records of one kind may share a name, such as a page that two files define.
    return list({row.id: row for row in made}.values())


def sync(store: Store, project_id: str) -> dict[str, int]:
    """Bring the index up to date. Does nothing when nothing changed."""
    counts = reindex_documents(store, project_id)
    wanted = records(store, project_id)
    with store.session() as session:
        stored = dict(session.execute(select(KnowledgeChunk.id, KnowledgeChunk.content_hash).where(
            KnowledgeChunk.project_id == project_id, KnowledgeChunk.kind != DOCUMENT)).all())  # type: ignore[arg-type]
    if stored == {row.id: row.content_hash for row in wanted}:
        return {"changed": counts, "removed": 0, "embedded": counts}
    found = index_records(store, project_id, wanted)
    return {**found, "changed": found["changed"] + counts, "embedded": found["embedded"] + counts}

