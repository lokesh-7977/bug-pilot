"""Comments on findings, and prompts for a person or a coding agent that fixes them."""
from datetime import datetime
from typing import Annotated, Literal

from bugpilot_core import fix_prompt, test_prompt
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import FindingRecord, FixPrompt, Project
from bugpilot_core.finding_store import OPEN, note
from bugpilot_core.fix_prompt import Mode
from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth
from bugpilot_api.testing import (
    FindingDetail,
    FindingView,
    finding_detail,
    finding_rows,
    finding_view,
    owned_finding,
)

router = APIRouter()


class CommentInput(StrictModel):
    text: str = Field(min_length=1, max_length=4000)


@router.post("/findings/{finding_id}/comments", response_model=FindingDetail, status_code=201)
def comment_finding(finding_id: str, body: CommentInput, who: Auth):
    if not body.text.strip():
        raise HTTPException(422, "The comment is empty")
    with api.store.session.begin() as session:
        record, project = owned_finding(session, who, finding_id)
        note(session, record, record.status, who.name, body.text.strip(), kind="comment")
        session.flush()
        result = finding_detail(session, record, project)
    api.store.audit(who.actor, "finding.comment", finding_id)
    return result


@router.get("/findings/{finding_id}/related", response_model=list[FindingView])
def related_findings(finding_id: str, who: Auth):
    """Open findings of the same page or the same kind, which may have the same cause."""
    with api.store.session() as session:
        record, project = owned_finding(session, who, finding_id)
        page = record.data.get("page_url") or ""
        rows = session.execute(finding_rows().where(
            FindingRecord.project_id == project.id, FindingRecord.id != record.id,
            FindingRecord.status.in_(OPEN),
            or_(FindingRecord.data["page_url"].as_string() == page,
                FindingRecord.title == record.title),
        ).order_by(FindingRecord.last_seen.desc()).limit(8))
        return [finding_view(*row) for row in rows]


class FixPromptView(StrictModel):
    id: str
    version: int
    mode: Mode
    origin: Literal["generated", "edited"]
    text: str
    actor: str
    created_at: datetime


class FixPromptDraft(StrictModel):
    # The mode that was used. Findings that nobody confirmed can only be investigated.
    mode: Mode
    text: str


class TestPrompt(StrictModel):
    text: str
    tests: int
    # Failing tests that did not fit. Ask for them by their ids.
    left_out: int


class FixPromptInput(StrictModel):
    finding_ids: list[str] = Field(min_length=1, max_length=fix_prompt.MAX_FINDINGS)
    mode: Mode = "detailed"
    # The edited text. Without it, the prompt is written again from what is known now.
    text: str | None = Field(default=None, min_length=1, max_length=fix_prompt.MAX_TEXT)


FindingIds = Annotated[list[str], Query(min_length=1, max_length=fix_prompt.MAX_FINDINGS)]


def chosen(
    session: Session, who: api.Principal, finding_ids: list[str],
) -> tuple[Project, list[FindingRecord]]:
    """The findings in the given order. They have to belong to one project."""
    found = [owned_finding(session, who, item) for item in dict.fromkeys(finding_ids)]
    if len({project.id for _, project in found}) != 1:
        raise HTTPException(422, "The findings belong to different projects")
    return found[0][1], [record for record, _ in found]


def view(row: FixPrompt) -> dict:
    return {key: getattr(row, key) for key in FixPromptView.model_fields}


@router.get("/fix-prompts", response_model=list[FixPromptView])
def fix_prompts(finding_id: FindingIds, who: Auth):
    """Stored versions for exactly these findings, newest first."""
    with api.store.session() as session:
        _, records = chosen(session, who, finding_id)
        return [view(row) for row in fix_prompt.versions(session, [item.id for item in records])]


@router.get("/fix-prompts/draft", response_model=FixPromptDraft)
def draft_fix_prompt(finding_id: FindingIds, who: Auth, mode: Mode = "detailed"):
    """Write the prompt from what is known now, without storing it."""
    with api.store.session() as session:
        project, records = chosen(session, who, finding_id)
        used, text = fix_prompt.build(session, project, records, mode)
        return {"mode": used, "text": text}


@router.post("/fix-prompts", response_model=FixPromptView, status_code=201)
def save_fix_prompt(body: FixPromptInput, who: Auth):
    with api.store.session.begin() as session:
        project, records = chosen(session, who, body.finding_ids)
        if body.text is None:
            mode, text = fix_prompt.build(session, project, records, body.mode)
            row = fix_prompt.keep(session, project, records, mode, text, "generated", who.name)
        else:
            row = fix_prompt.keep(session, project, records, body.mode, body.text, "edited", who.name)
        result = view(row)
    api.store.audit(who.actor, "fix_prompt.save", result["id"])
    return result


@router.get("/runs/{run_id}/test-prompt", response_model=TestPrompt)
def failing_test_prompt(
    run_id: str, who: Auth,
    test_id: Annotated[list[str], Query(max_length=test_prompt.MAX_TESTS)] = [],  # noqa: B006
    workflow: Annotated[str, Query(max_length=40)] = "",
):
    """What to give to a developer or a coding agent about tests that did not pass."""
    with api.store.session() as session:
        text, tests, left_out = test_prompt.build(
            session, api.owned_run(session, who, run_id), test_id, workflow)
    if not tests:
        raise HTTPException(404, "No failing test matches")
    return {"text": text, "tests": tests, "left_out": left_out}
