"""Requirements, source code and the application map with its coverage."""
import asyncio
import re
from datetime import datetime
from typing import Annotated, Literal

import httpx
from bugpilot_core import access, app_map, plan
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import AiUsage, Case, Project, Requirement, SourceSnapshot, now
from bugpilot_core.knowledge import ingest, remove_source
from bugpilot_core.model import ModelError, connect
from bugpilot_core.requirements import (
    MAX_FILE,
    DocumentError,
    RequirementStatus,
    add_requirement,
    change_text,
    extract,
    import_rules,
    read_document,
)
from bugpilot_core.source_code import MAX_ARCHIVE, SourceError, analyse
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth

router = APIRouter()


def upload(file: UploadFile, limit: int) -> bytes:
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, f"The file is larger than {limit // 1_000_000} MB")
    return content


# Requirements

class RequirementChange(StrictModel):
    version: int
    text: str
    actor: str
    until: datetime


class RequirementView(StrictModel):
    id: str
    key: str
    title: str
    text: str
    feature: str
    source: str
    line: int | None
    status: RequirementStatus
    version: int
    history: list[RequirementChange]
    tests: int
    updated_at: datetime


class RequirementInput(StrictModel):
    text: str = Field(min_length=3, max_length=4000)
    feature: str = Field(default="", max_length=120)


class RequirementUpdate(StrictModel):
    text: str | None = Field(default=None, min_length=3, max_length=4000)
    feature: str | None = Field(default=None, max_length=120)
    status: Literal["proposed", "accepted", "rejected"] | None = None


class ReviewInput(StrictModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    status: Literal["proposed", "accepted", "rejected"]


class ImportResult(StrictModel):
    source: str
    characters: int
    added: int
    changed: int
    unchanged: int
    outdated: int
    # Set when the text could not be indexed for use by an AI model.
    warning: str | None


def links(session: Session, project_id: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for names in session.scalars(select(Case.requirements).where(
            Case.project_id == project_id, Case.status != "rejected")):
        for name in names:
            counts[name] = counts.get(name, 0) + 1
    return counts


def requirement_view(row: Requirement, tests: int) -> dict:
    return {**{name: getattr(row, name) for name in RequirementView.model_fields
               if name != "tests"}, "tests": tests}


def owned_requirement(session: Session, who: api.Principal, requirement_id: str) -> Requirement:
    row = session.get(Requirement, requirement_id)
    if row is None:
        raise HTTPException(404, "Requirement not found")
    api.owned_project(session, who, row.project_id, "Requirement not found")
    return row


@router.get("/projects/{project_id}/requirements", response_model=list[RequirementView])
def requirements(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        counts = links(session, project_id)
        return [requirement_view(row, counts.get(row.key, 0)) for row in session.scalars(
            select(Requirement).where(Requirement.project_id == project_id)
            .order_by(Requirement.number))]


@router.post("/projects/{project_id}/requirements", response_model=RequirementView, status_code=201)
def create_requirement(project_id: str, body: RequirementInput, who: Auth):
    """A requirement needs no further review when an approver writes it."""
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        accepted = api.may(session, who, project, "approve")
        row = add_requirement(session, project_id, body.text.strip(), feature=body.feature,
                              status="accepted" if accepted else "proposed")
        result = requirement_view(row, 0)
    api.store.audit(who.actor, "requirement.create", result["id"])
    return result


@router.patch("/requirements/{requirement_id}", response_model=RequirementView)
def update_requirement(requirement_id: str, body: RequirementUpdate, who: Auth):
    with api.store.session.begin() as session:
        row = owned_requirement(session, who, requirement_id)
        project = session.get(Project, row.project_id)
        assert project
        approver = api.may(session, who, project, "approve")
        if body.status not in {None, "proposed", row.status} and not approver:
            raise HTTPException(403, "Your role cannot accept or reject requirements")
        if body.text is not None and body.text.strip() != row.text:
            change_text(row, body.text.strip(), who.actor)
            if not approver:
                row.status = "proposed"
        if body.feature is not None:
            row.feature = body.feature
        if body.status is not None:
            row.status = body.status
        row.updated_at = now()
        session.flush()
        result = requirement_view(row, links(session, row.project_id).get(row.key, 0))
    api.store.audit(who.actor, "requirement.update", requirement_id)
    return result


@router.post("/projects/{project_id}/requirements/review")
def review_requirements(project_id: str, body: ReviewInput, who: Auth) -> dict[str, int]:
    """Accept or reject several at once."""
    with api.store.session.begin() as session:
        api.owned_project(session, who, project_id)
        rows = list(session.scalars(select(Requirement).where(
            Requirement.project_id == project_id, Requirement.id.in_(body.ids))))
        for row in rows:
            row.status, row.updated_at = body.status, now()
    api.store.audit(who.actor, f"requirement.{body.status}", project_id)
    return {"updated": len(rows)}


@router.delete("/requirements/{requirement_id}")
def delete_requirement(requirement_id: str, who: Auth):
    with api.store.session.begin() as session:
        session.delete(owned_requirement(session, who, requirement_id))
    api.store.audit(who.actor, "requirement.delete", requirement_id)
    return {"status": "deleted"}


@router.post("/projects/{project_id}/documents", response_model=ImportResult, status_code=201)
def import_document(
    project_id: str, who: Auth, file: Annotated[UploadFile, File()],
    name: Annotated[str, Form(max_length=500)] = "",
):
    """Read a document, propose the rules in it, and index its text for AI test planning.

    Importing a document with the same name again compares the two versions.
    """
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
    filename = file.filename or "document.txt"
    source = name.strip() or filename
    try:
        text = read_document(filename, upload(file, MAX_FILE))
    except DocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
    with api.store.session.begin() as session:
        counts = import_rules(session, project_id, source[:500], extract(text), who.actor)
    warning = None
    try:
        ingest(api.store, project_id, source[:500], text)
    except Exception as exc:
        # The rules are saved. Only the AI model misses the surrounding text.
        warning = f"The text could not be indexed for AI ({type(exc).__name__}). Import it again later"
    api.store.audit(who.actor, "document.import", project_id)
    return {"source": source, "characters": len(text), "warning": warning, **counts}


@router.delete("/projects/{project_id}/documents")
def delete_document(project_id: str, source: str, who: Auth):
    """Remove a document with the requirements that came from it."""
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
    indexed = remove_source(api.store, project_id, source)
    with api.store.session.begin() as session:
        removed = session.execute(delete(Requirement).where(
            Requirement.project_id == project_id, Requirement.source == source,
        ).returning(Requirement.id)).all()
    if not indexed and not removed:
        raise HTTPException(404, "Document not found")
    api.store.audit(who.actor, "document.delete", project_id)
    return {"status": "deleted", "requirements": len(removed)}


# Source code

class RouteView(StrictModel):
    kind: Literal["page", "endpoint"]
    method: str
    path: str
    file: str
    line: int


class AnalysisView(StrictModel):
    files: int
    languages: dict[str, int]
    frameworks: list[str]
    routes: list[RouteView]
    test_files: int
    unreadable_files: int


class SnapshotView(StrictModel):
    id: str
    name: str
    revision: str
    analysis: AnalysisView
    created_at: datetime


class RepositoryInput(StrictModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
    # A branch, tag or commit. Empty means the default branch.
    ref: str = Field(default="", max_length=250, pattern=r"^[A-Za-z0-9_./-]*$")


def save_snapshot(project_id: str, name: str, revision: str, archive: bytes, who: api.Principal):
    try:
        analysis = analyse(archive)
    except SourceError as exc:
        raise HTTPException(422, str(exc)) from exc
    with api.store.session.begin() as session:
        # Only the latest analysis describes the application.
        session.execute(delete(SourceSnapshot).where(SourceSnapshot.project_id == project_id))
        row = SourceSnapshot(project_id=project_id, name=name[:300], revision=revision[:100],
                             analysis=analysis)
        session.add(row)
        session.flush()
        result = {key: getattr(row, key) for key in SnapshotView.model_fields}
    api.store.audit(who.actor, "source.analyse", project_id)
    return result


@router.get("/projects/{project_id}/source", response_model=SnapshotView | None)
def source_snapshot(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        row = session.scalar(select(SourceSnapshot).where(SourceSnapshot.project_id == project_id)
                             .order_by(SourceSnapshot.created_at.desc()).limit(1))
        return {key: getattr(row, key) for key in SnapshotView.model_fields} if row else None


@router.post("/projects/{project_id}/source", response_model=SnapshotView, status_code=201)
def analyse_archive(
    project_id: str, who: Auth, file: Annotated[UploadFile, File()],
    revision: Annotated[str, Form(max_length=100)] = "",
):
    """Find pages and endpoints in a zip file of source code. The code is not stored."""
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
    return save_snapshot(project_id, file.filename or "Archive", revision,
                         upload(file, MAX_ARCHIVE), who)


@router.post("/projects/{project_id}/source/github", response_model=SnapshotView, status_code=201)
def analyse_repository(project_id: str, body: RepositoryInput, who: Auth):
    """Analyse a GitHub repository. Private ones must be on the list of the operator."""
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
    settings = api.configured()
    listed = {item.strip().lower() for item in settings.github_repositories.split(",")}
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "BugPilot"}
    if settings.github_token and body.repository.lower() in listed:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    archive = bytearray()
    try:
        # The redirect goes to another host of GitHub. httpx drops the token there.
        with httpx.stream(
            "GET", f"https://api.github.com/repos/{body.repository}/zipball/{body.ref}".rstrip("/"),
            headers=headers, follow_redirects=True, timeout=60,
        ) as response:
            if response.status_code in {401, 403, 404}:
                raise HTTPException(422, "GitHub does not show this repository or branch. A private "
                                         "repository has to be listed under Integrations")
            response.raise_for_status()
            for part in response.iter_bytes():
                archive += part
                if len(archive) > MAX_ARCHIVE:
                    raise HTTPException(422, "The repository is larger than 50 MB")
            found = re.search(r"-([0-9a-f]{7,40})\.zip",
                              response.headers.get("content-disposition", ""))
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"GitHub could not be reached ({type(exc).__name__})") from exc
    return save_snapshot(project_id, body.repository, found[1] if found else body.ref,
                         bytes(archive), who)


@router.delete("/projects/{project_id}/source")
def delete_source(project_id: str, who: Auth):
    with api.store.session.begin() as session:
        api.owned_project(session, who, project_id)
        session.execute(delete(SourceSnapshot).where(SourceSnapshot.project_id == project_id))
    api.store.audit(who.actor, "source.delete", project_id)
    return {"status": "deleted"}


# Application map

class MapEdit(StrictModel):
    key: str = Field(min_length=1, max_length=2000)
    # Null keeps it. An empty text returns to the detected feature.
    feature: str | None = Field(default=None, max_length=120)
    hidden: bool | None = None


class ProposedTests(StrictModel):
    created: int
    case_ids: list[str]


@router.get("/projects/{project_id}/map", response_model=app_map.ApplicationMap)
def application_map(project_id: str, who: Auth):
    """Pages, forms and endpoints, where each is known from, and which are tested."""
    with api.store.session() as session:
        return app_map.build(session, api.owned_project(session, who, project_id))


@router.patch("/projects/{project_id}/map", status_code=204)
def edit_map(project_id: str, body: MapEdit, who: Auth) -> None:
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        edits = dict(project.map_edits or {})
        edit = dict(edits.get(body.key, {}))
        if body.feature is not None:
            edit["feature"] = body.feature.strip()
        if body.hidden is not None:
            edit["hidden"] = body.hidden
        edits[body.key] = {name: value for name, value in edit.items() if value}
        project.map_edits = {key: value for key, value in edits.items() if value}
        if len(edits) > 2000:
            raise HTTPException(422, "Too many changes to the map")
    api.store.audit(who.actor, "map.edit", project_id)


@router.post("/projects/{project_id}/map/tests", response_model=ProposedTests, status_code=201)
def propose_tests(project_id: str, who: Auth):
    """Draft a test for every observed page that has none. Each waits for approval."""
    from bugpilot_api.testing import check_room

    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        made = app_map.propose_page_tests(session, project, who.name)
        check_room(session, project_id, 0)
        ids = [case.id for case in made]
    api.store.audit(who.actor, "plan.propose", project_id)
    return {"created": len(ids), "case_ids": ids}


class SuggestInput(StrictModel):
    # Empty means the first accepted requirements without a test.
    requirement_ids: list[str] = Field(default_factory=list, max_length=plan.MAX_REQUIREMENTS)


class UnclearRequirement(StrictModel):
    requirement: str
    question: str


class SuggestedTests(StrictModel):
    created: int
    case_ids: list[str]
    discarded: list[str]
    unclear: list[UnclearRequirement]
    model: str
    cost_usd: float


@router.post("/projects/{project_id}/plan/suggest", response_model=SuggestedTests, status_code=201)
def suggest_tests(project_id: str, body: SuggestInput, who: Auth):
    """Let the AI model draft tests for requirements. This costs money, up to the run limit."""
    from bugpilot_api.testing import check_room

    settings = api.configured()
    if reason := settings.ai_blocked():
        raise HTTPException(503, f"AI is not set up. {reason}")
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        wanted = body.requirement_ids
        if not wanted:
            missing = set(app_map.build(session, project).untested_requirements)
            wanted = [row.id for row in session.scalars(select(Requirement).where(
                Requirement.project_id == project_id).order_by(Requirement.number))
                if row.key in missing][:plan.MAX_REQUIREMENTS]
        rows = list(session.scalars(select(Requirement).where(
            Requirement.project_id == project_id, Requirement.id.in_(wanted),
            Requirement.status == "accepted").order_by(Requirement.number)))
        if not rows:
            raise HTTPException(422, "There is no accepted requirement without a test")
        check_room(session, project_id, plan.MAX_DRAFTS)
        try:
            access.check_spending(
                session, project, float(settings.max_authorized_run_cost_usd))
            result = asyncio.run(plan.suggest(session, settings, project, rows, who.name))
        except ModelError as exc:
            raise HTTPException(502, f"The AI model gave no answer: {exc}") from exc
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        session.add(AiUsage(project_id=project.id, workspace_id=project.workspace_id,
                            cost_usd=result["cost_usd"]))
    api.store.audit(who.actor, "plan.suggest", project_id)
    return result


class AiCheck(StrictModel):
    works: bool
    # What the provider said, or what is missing.
    message: str
    models: list[str]


@router.get("/ai/check", response_model=AiCheck)
def check_ai(_: api.Operator):
    """Ask the provider which models the key may use. This costs nothing."""
    settings = api.configured()
    if reason := settings.ai_blocked():
        return {"works": False, "message": reason, "models": []}

    async def names() -> list[str]:
        provider = connect(settings)
        try:
            return await provider.models()
        finally:
            await provider.close()

    model = settings.ai.model
    try:
        models = asyncio.run(names())
    except ModelError as exc:
        return {"works": False, "message": str(exc), "models": []}
    if model not in models and f"{model}:latest" not in models:
        return {"works": False, "message": f"The key works, but the model {model} is not offered",
                "models": models[:300]}
    return {"works": True, "message": f"{model} is available", "models": models[:300]}
