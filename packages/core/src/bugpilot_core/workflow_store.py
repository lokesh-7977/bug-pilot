"""Stored workflows and value tables.

A workflow, its rows and the event that announces them are written in one transaction, so a report
that is shown is also stored. Each event has a key of its own: writing it twice changes nothing."""
import hashlib
from collections.abc import Iterator
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.orm import Session

from bugpilot_core import navigation_store
from bugpilot_core import workflows as flow
from bugpilot_core.database import (
    Case,
    Event,
    Execution,
    Requirement,
    Run,
    Store,
    WorkflowCase,
    WorkflowRecord,
    now,
)
from bugpilot_core.finding_store import record_report

KINDS = {"workflows", "workflow_started", "case", "workflow_report", navigation_store.KIND}


def reserve_press(store: Store, run_id: str, owner: str, execution: str, step: int) -> None:
    """Commit before clicking. Lost acknowledgements require review, never a second click."""
    digest = hashlib.sha256(f"{run_id}:{execution}:{step}".encode()).hexdigest()
    key = "press:" + digest
    with store.session.begin() as session:
        run = session.scalar(select(Run).where(
            Run.id == run_id, Run.lease_owner == owner, Run.lease_until > now(),
            Run.status.in_(("running", "pause_requested"))).with_for_update())
        if not run:
            raise RuntimeError("Inactive worker cannot submit a form")
        if session.scalar(select(Event.id).where(Event.key == key)) is not None:
            raise RuntimeError("Previous submission outcome unknown. Manual review required")
        session.add(Event(run_id=run_id, kind="write_intent", key=key,
                          payload={"execution": execution, "step": step}))


# What a person can search in, and what the table can be sorted by.
SEARCHED = (WorkflowCase.title, WorkflowCase.field, WorkflowCase.value, WorkflowCase.expected,
            WorkflowCase.actual)
SORTED: dict[str, Any] = {
    "position": WorkflowCase.position, "title": WorkflowCase.title, "field": WorkflowCase.field,
    "value": WorkflowCase.value, "category": WorkflowCase.category, "status": WorkflowCase.status,
    "duration_ms": WorkflowCase.duration_ms,
}
COLUMNS = ("workflow_name", "page_url", "title", "field", "action", "value", "category", "seed",
           "preconditions", "expected", "oracle", "actual", "status", "duration_ms", "evidence",
           "findings", "cleanup", "id")


def _save_workflow(session: Session, run: Run, item: dict) -> WorkflowRecord:
    row = session.scalar(select(WorkflowRecord).where(
        WorkflowRecord.run_id == run.id, WorkflowRecord.key == item["id"]))
    if row is None:
        row = WorkflowRecord(run_id=run.id, project_id=run.project_id, key=item["id"])
        session.add(row)
    row.position, row.kind, row.name = item["position"], item["kind"], item["name"]
    row.page_url, row.status, row.data = item["page_url"][:2000], item["status"], item
    if item["status"] not in flow.OPEN:
        row.finished_at = row.finished_at or now()
    elif item["status"] == "running":
        row.started_at = row.started_at or now()
    session.flush()
    return row


def _save_cases(session: Session, run_id: str, workflow_id: str, rows: list[dict]) -> None:
    known = {row.key: row for row in session.scalars(
        select(WorkflowCase).where(WorkflowCase.workflow_id == workflow_id))}
    for item in rows:
        row = known.get(item["id"])
        if row is None:
            row = known[item["id"]] = WorkflowCase(
                run_id=run_id, workflow_id=workflow_id, key=item["id"], position=len(known))
            session.add(row)
        for name in ("title", "field", "value", "category", "expected", "actual", "status",
                     "duration_ms"):
            setattr(row, name, item[name])
        row.data = item


def record(store: Store, run_id: str, kind: str, payload: dict, *, owner: str | None = None) -> None:
    """Store what a run says about its workflows, together with the event."""
    with store.session.begin() as session:
        run = session.get(Run, run_id, with_for_update=True)
        if owner and (not run or run.lease_owner != owner):
            raise RuntimeError("Workflow owner changed")
        if run is None:
            return
        if owner and kind == "workflow_started" and run.request.get("whole_site"):
            # Discovery is now checkpointed. Never restart an uncheckpointed graph from scratch.
            run.resume_state = {"recover_graph": True}
        record_in(session, run, kind, payload)


def record_in(session: Session, run: Run, kind: str, payload: dict) -> None:
    key = None
    if kind == navigation_store.KIND:
        navigation_store.record_in(session, run, payload)
        return
    if kind == "workflows":
        for item in payload["workflows"]:
            if item["status"] in {"waiting", "skipped"}:
                _save_workflow(session, run, item)
    elif kind == "case":
        owner = session.scalar(select(WorkflowRecord.id).where(
            WorkflowRecord.run_id == run.id, WorkflowRecord.key == payload["workflow"]))
        if owner:
            _save_cases(session, run.id, owner, [payload])
    else:
        item = payload["workflow"]
        key = f"{run.id}:{item['id']}:{kind}"
        if session.scalar(select(Event.id).where(Event.key == key)):
            return
        row = _save_workflow(session, run, item)
        _save_cases(session, run.id, row.id, payload["cases"])
        # People can already work on them while the run goes on. The event itself stays small.
        record_report(session, run, payload)
        payload = {name: value for name, value in payload.items() if name != "findings"}
    session.add(Event(run_id=run.id, kind=kind, payload=payload, key=key))


def wrap(session: Session, run: Run, report: dict) -> None:
    """Runs of saved tests and journeys are a single workflow, with the same report as others."""
    kind, base = report.get("kind"), {"cleanup": "See the cleanup tests of this run"}
    if kind == "tests":
        item = flow.workflow(1, kind, run.request.get("objective") or "Saved tests", "",
                             "Run the saved tests in their order")
        rows = []
        for done, case in session.execute(select(Execution, Case).join(Case).where(
                Execution.run_id == run.id).order_by(Execution.created_at)):
            detail = done.detail or {}
            rows.append(flow.row(
                item, done.id, case.title, "saved", status=done.status, action="Run the saved test",
                value=f"Version {done.case_version}", duration_ms=done.duration_ms,
                expected=str(detail.get("expected") or "Every step of the test works"),
                oracle=f"Saved test “{case.title}”, version {done.case_version}",
                actual=str(detail.get("actual") or detail.get("reason") or
                           ("Every step worked" if done.status == "passed" else "")),
                evidence=list(detail.get("screenshots") or [])[:5], cleanup="Nothing to clean up"))
        item["findings"] = [entry["id"] for entry in report.get("findings") or []
                            if "attempts" in entry.get("verification", {})]
        base = {"cleanup": "; ".join(
            f"{entry['title']}: {entry['status']}" for entry in report.get("fixtures") or []
            if entry["stage"] == "cleanup") or "No cleanup tests were set up for this run"}
    elif kind == "journey":
        journey = report.get("journey") or {}
        item = flow.workflow(1, kind, journey.get("goal") or "Journey", "", "Reach the goal")
        rows = [flow.row(item, str(number), entry["why"] or entry["action"], "step",
                         status="blocked" if entry["problem"] else "passed", action=entry["action"],
                         expected="The browser can do this", oracle="Chosen by the model",
                         actual=entry["problem"] or "Done", cleanup="Nothing to clean up")
                for number, entry in enumerate(journey.get("steps") or [], 1)]
        item["reason"] = journey.get("reason") or ""
        base = {"cleanup": "The journey may have changed data" if journey.get("allowed_changes")
                else "Nothing was changed, because the browser refused every change"}
    else:
        return
    seconds = float(report.get("elapsed_seconds") or 0)
    item, rows = flow.close(item, rows, report.get("findings") or [], round(seconds * 1000),
                            float(report.get("estimated_cost_usd") or 0), item["reason"],
                            "cancelled" if run.status == "cancelled" else "skipped")
    if kind == "journey" and journey.get("outcome") != "reached" and item["status"] != "cancelled":
        item["status"] = "inconclusive"
    record_in(session, run, "workflow_report", {"workflow": {**item, **base}, "cases": rows})


def abandon(session: Session, run: Run, reason: str) -> int:
    """A run that stopped in the middle keeps what it has, and says what is missing."""
    rows = session.scalars(select(WorkflowRecord).where(
        WorkflowRecord.run_id == run.id, WorkflowRecord.status.in_(flow.OPEN))).all()
    cancelled = run.status == "cancelled"
    for row in rows:
        cases = [case.data for case in session.scalars(select(WorkflowCase).where(
            WorkflowCase.workflow_id == row.id).order_by(WorkflowCase.position))]
        running = row.status == "running"
        # The test that was under way may have saved something, and nobody saw how it ended.
        item = {**row.data, "findings": []}
        done, cases = flow.close(item, cases, [], item["duration_ms"], item["cost_usd"], reason,
                                 "cancelled" if cancelled else "skipped")
        done["findings"] = row.data["findings"]
        if running and not cancelled:
            done["status"] = "execution_error"
            done["cleanup"] = ("Unknown. The last test was interrupted, so look in the application "
                               f"for records that start with QA. Before it: {done['cleanup']}")
        record_in(session, run, "workflow_report", {"workflow": done, "cases": cases})
    return len(rows)


def approved_rules(store: Store, project_id: str) -> list[dict]:
    """The requirements that a person accepted. Only these can make a search result wrong."""
    with store.session() as session:
        return [{"key": row.key, "version": row.version, "title": row.title, "text": row.text}
                for row in session.scalars(select(Requirement).where(
                    Requirement.project_id == project_id, Requirement.status == "accepted")
                    .order_by(Requirement.number))]


def case_query(
    run_id: str, workflow: str = "", status: str = "", category: str = "", search: str = "",
    sort: str = "position", descending: bool = False,
) -> Select:
    query = select(WorkflowCase).join(WorkflowRecord).where(WorkflowCase.run_id == run_id)
    if workflow:
        query = query.where(WorkflowRecord.key == workflow)
    if status:
        query = query.where(WorkflowCase.status == status)
    if category:
        query = query.where(WorkflowCase.category == category)
    if search.strip():
        text = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        matches: list[ColumnElement[bool]] = [
            column.ilike(f"%{text}%", escape="\\") for column in SEARCHED]
        query = query.where(or_(*matches))
    column = SORTED.get(sort, WorkflowCase.position)
    first = [column.desc() if descending else column.asc()] if sort != "position" else []
    return query.order_by(*first, WorkflowRecord.position, WorkflowCase.position)


def case_page(session: Session, query: Select, limit: int, offset: int) -> tuple[int, list[dict]]:
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    return total, [row.data for row in session.scalars(query.limit(limit).offset(offset))]


def csv_cell(value: Any) -> str:
    """A spreadsheet must show the value, and never run it as a formula."""
    text = "; ".join(map(str, value)) if isinstance(value, list) else "" if value is None else str(value)
    return f"'{text}" if text[:1] in {"=", "+", "-", "@", "\t", "\r"} else text


def csv_rows(rows: list[dict]) -> Iterator[list[str]]:
    yield list(COLUMNS)
    for row in rows:
        yield [csv_cell(row.get(column)) for column in COLUMNS]
