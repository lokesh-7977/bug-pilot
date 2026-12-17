"""Workflows of a run, their reports, and the value table with search, filters and export."""
import csv
import io
import json
from typing import Annotated, Literal

from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import WorkflowRecord
from bugpilot_core.workflow_store import case_page, case_query, csv_rows
from bugpilot_core.workflows import CATEGORIES, SAVED
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import Select, select

from bugpilot_api import main as api
from bugpilot_api.main import Auth
from bugpilot_api.views import CaseRow, CaseStatus, WorkflowView

router = APIRouter()
# More rows than this do not belong in one download.
MAX_EXPORT = 20_000

SortKey = Literal["position", "title", "field", "value", "category", "status", "duration_ms"]


class CasePage(StrictModel):
    total: int
    items: list[CaseRow]


def filtered(
    run_id: str,
    workflow: Annotated[str, Query(max_length=40)] = "",
    status: CaseStatus | None = None,
    category: Annotated[str, Query(max_length=20)] = "",
    search: Annotated[str, Query(max_length=200)] = "",
    sort: SortKey = "position",
    descending: bool = False,
) -> Select:
    if category and category not in {*CATEGORIES, *(name for name, _ in SAVED.values())}:
        raise HTTPException(422, "Unknown category")
    return case_query(run_id, workflow, status or "", category, search, sort, descending)


Filtered = Annotated[Select, Depends(filtered)]


@router.get("/runs/{run_id}/workflows", response_model=list[WorkflowView])
def run_workflows(run_id: str, who: Auth):
    """The queue in its order. At most one of them is running."""
    with api.store.session() as session:
        api.owned_run(session, who, run_id)
        return [row.data for row in session.scalars(select(WorkflowRecord).where(
            WorkflowRecord.run_id == run_id).order_by(WorkflowRecord.position))]


@router.get("/runs/{run_id}/cases", response_model=CasePage)
def run_cases(
    run_id: str, who: Auth, query: Filtered,
    limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
):
    with api.store.session() as session:
        api.owned_run(session, who, run_id)
        total, items = case_page(session, query, limit, offset)
        return {"total": total, "items": items}


@router.get("/runs/{run_id}/cases/export/{kind}")
def export_cases(run_id: str, kind: Literal["csv", "json"], who: Auth, query: Filtered):
    """The rows that the same filters show, as a file."""
    with api.store.session() as session:
        api.owned_run(session, who, run_id)
        _, rows = case_page(session, query, MAX_EXPORT, 0)
    api.store.audit(who.actor, "run.export_cases", run_id)
    name = f"bugpilot-{run_id[:8]}-tests.{kind}"
    if kind == "json":
        body = json.dumps([CaseRow.model_validate(row).model_dump() for row in rows],
                          ensure_ascii=False, indent=1)
        media = "application/json"
    else:
        target = io.StringIO()
        csv.writer(target, lineterminator="\r\n").writerows(csv_rows(rows))
        # Without this mark, spreadsheets read other alphabets wrongly.
        body, media = "\ufeff" + target.getvalue(), "text/csv"
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"'})


