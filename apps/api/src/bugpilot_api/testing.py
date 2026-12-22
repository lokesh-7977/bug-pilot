"""Findings over time, saved tests, suites, environments and API contracts."""
import re
import shutil
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from bugpilot_core import access, accounts, environments, fix_prompt, launch, sign_in
from bugpilot_core.cases import (
    SPEC,
    AnySpec,
    CaseInput,
    CaseSpec,
    CaseStatus,
    CaseUpdate,
    EnvironmentInput,
    EnvironmentKind,
    ExecutionStatus,
    Hooks,
    InboxInput,
    Login,
    Priority,
    Risk,
    SavedTestsRequest,
    SuiteCategory,
    max_risk,
    spec_risk,
)
from bugpilot_core.contracts import RunRequest, StrictModel
from bugpilot_core.database import (
    ApiContract,
    Case,
    CaseVersion,
    Environment,
    Execution,
    FindingEvent,
    FindingRecord,
    HealingEvent,
    Membership,
    Project,
    Run,
    RunInput,
    Schedule,
    Suite,
    SuiteCase,
    User,
    now,
)
from bugpilot_core.exports import junit, markdown, python_code
from bugpilot_core.finding_store import (
    FindingStatus,
    NotRepeatable,
    Stage,
    case_for,
    create_case,
    set_status,
    spec_for,
    stage_of,
    work_on,
)
from bugpilot_core.journeys import JourneyRequest
from bugpilot_core.lifecycle import STREAMING, publish_pending
from bugpilot_core.openapi import (
    ContractError,
    compare,
    content_hash,
    generate_tests,
    operations,
    parse,
)
from bugpilot_core.quality import FINISHED
from bugpilot_core.sessions import state_cipher
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth
from bugpilot_api.views import Severity

router = APIRouter()
MAX_CASES = 2000
HISTORY = 10


class StartedRun(StrictModel):
    run_id: str
    status: Literal["queued"]


# Findings

class FindingView(StrictModel):
    id: str
    project_id: str
    project_name: str
    fingerprint: str
    title: str
    category: str
    severity: Severity
    status: FindingStatus
    basis: Literal["deterministic", "heuristic", "ai"]
    page_url: str
    occurrences: int
    first_seen: datetime
    last_seen: datetime
    last_run_id: str
    case_id: str | None
    # How far the work on it is. This says nothing about whether it is fixed.
    stage: Stage
    assignee: str


class FindingEventView(StrictModel):
    id: int
    kind: Literal["status", "work", "comment"]
    status: FindingStatus
    actor: str
    note: str
    run_id: str | None
    created_at: datetime


class FindingDetail(FindingView):
    # The finding as the latest run reported it.
    data: dict[str, Any]
    history: list[FindingEventView]
    can_save_test: bool
    # People who may work on it.
    people: list[str]
    verify_run_id: str | None


class FindingPatch(StrictModel):
    status: Literal["false_positive", "ignored", "resolved", "reopened"] | None = None
    severity: Severity | None = None
    note: str = Field(default="", max_length=500)
    stage: Literal["open", "in_progress", "fix_submitted"] | None = None
    # The name of a member. An empty text means nobody.
    assignee: str | None = Field(default=None, max_length=100)


def finding_rows():
    """Findings with their project, their test, and whether a run checks their fix right now."""
    case_id = select(Case.id).where(Case.finding_id == FindingRecord.id).order_by(
        Case.created_at).limit(1).scalar_subquery()
    checking = select(Run.id).where(
        Run.id == FindingRecord.verify_run_id, Run.status.in_(STREAMING)).exists()
    return select(FindingRecord, Project, case_id, checking).join(Project)


def people_of(session: Session, project: Project) -> list[str]:
    if project.workspace_id:
        names = session.scalars(select(User.name).join(Membership).where(
            Membership.workspace_id == project.workspace_id, User.active))
    else:
        names = session.scalars(select(User.name).where(User.id == project.owner_id))
    operator = session.scalar(select(User.name).where(User.id == accounts.OPERATOR))
    return sorted({*names, operator or "operator"})


def finding_view(
    record: FindingRecord, project: Project, case_id: str | None, checking: bool,
) -> dict:
    return {
        "id": record.id, "project_id": project.id, "project_name": project.name,
        "fingerprint": record.fingerprint, "title": record.title, "category": record.category,
        "severity": record.severity, "status": record.status, "basis": record.basis,
        "page_url": record.data.get("page_url") or "", "occurrences": record.occurrences,
        "first_seen": record.first_seen, "last_seen": record.last_seen,
        "last_run_id": record.last_run_id, "case_id": case_id,
        "stage": stage_of(record, checking), "assignee": record.assignee,
    }


def repeatable(record: FindingRecord) -> bool:
    """Can BugPilot check by itself whether it is fixed?"""
    try:
        spec_for(record.data)
    except (NotRepeatable, ValueError, KeyError):
        return False
    return True


def owned_finding(session: Session, who: api.Principal, finding_id: str) -> tuple[FindingRecord, Project]:
    record = session.get(FindingRecord, finding_id)
    if record is None:
        raise HTTPException(404, "Finding not found")
    return record, api.owned_project(session, who, record.project_id, "Finding not found")


def finding_detail(session: Session, record: FindingRecord, project: Project) -> dict:
    case_id, checking = session.execute(
        finding_rows().where(FindingRecord.id == record.id)).one()[2:]
    history = session.scalars(select(FindingEvent).where(FindingEvent.finding_id == record.id)
                              .order_by(FindingEvent.id.desc()).limit(100))
    return {
        **finding_view(record, project, case_id, checking), "data": record.data,
        "can_save_test": bool(case_id) or repeatable(record),
        "people": sorted({*people_of(session, project), *filter(None, [record.assignee])}),
        "verify_run_id": record.verify_run_id,
        "history": [{"id": e.id, "kind": e.kind, "status": e.status, "actor": e.actor, "note": e.note,
                     "run_id": e.run_id, "created_at": e.created_at} for e in history],
    }


@router.get("/findings", response_model=list[FindingView])
def findings(
    who: Auth, project_id: str | None = None, status: FindingStatus | None = None,
    severity: Severity | None = None, category: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None, run_id: str | None = None,
    open_only: bool = False, assignee: Annotated[str | None, Query(max_length=100)] = None,
    fingerprint: Annotated[str | None, Query(max_length=100)] = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
):
    """Newest sighting first. Continue with the last `last_seen` as `before`."""
    query = finding_rows().order_by(FindingRecord.last_seen.desc()).limit(limit)
    query = api.visible_projects(query, who)
    for column, value in ((FindingRecord.project_id, project_id), (FindingRecord.status, status),
                          (FindingRecord.severity, severity), (FindingRecord.category, category),
                          (FindingRecord.last_run_id, run_id),
                          (FindingRecord.assignee, assignee),
                          (FindingRecord.fingerprint, fingerprint)):
        if value:
            query = query.where(column == value)
    if open_only:
        query = query.where(FindingRecord.status.in_(
            ["suspected", "verified", "intermittent", "reopened"]))
    if q:
        query = query.where(FindingRecord.title.icontains(q, autoescape=True))
    if before:
        query = query.where(FindingRecord.last_seen < before)
    with api.store.session() as session:
        return [finding_view(*row) for row in session.execute(query)]


@router.get("/findings/{finding_id}", response_model=FindingDetail)
def get_finding(finding_id: str, who: Auth):
    with api.store.session() as session:
        return finding_detail(session, *owned_finding(session, who, finding_id))


@router.patch("/findings/{finding_id}", response_model=FindingDetail)
def update_finding(finding_id: str, body: FindingPatch, who: Auth):
    """Record a person's decision. The evidence stays as it was."""
    with api.store.session.begin() as session:
        record, project = owned_finding(session, who, finding_id)
        if body.status == "resolved" and record.status != "resolved" and repeatable(record):
            raise HTTPException(409, "BugPilot can check this itself. Say that the fix is submitted, "
                                     "then check it again. It is resolved when its test passes")
        if body.assignee and body.assignee not in {who.name, *people_of(session, project)}:
            raise HTTPException(422, "This person is not in the workspace")
        if body.stage and stage_of(record, False) == "closed" and body.status != "reopened":
            raise HTTPException(409, "This finding is closed. Open it again first")
        if body.severity and body.severity != record.severity:
            previous, record.severity = record.severity, body.severity
            set_status(session, record, record.status, who.name,
                       f"Severity changed from {previous} to {body.severity}. {body.note}".strip())
        if body.status:
            set_status(session, record, body.status, who.name, body.note)
        work_on(session, record, who.name, body.stage, body.assignee)
        session.flush()
        result = finding_detail(session, record, project)
    api.store.audit(who.actor, "finding.update", finding_id)
    return result


@router.post("/findings/{finding_id}/test", status_code=201)
def save_finding_test(finding_id: str, who: Auth):
    """Keep a test that fails while this defect exists."""
    with api.store.session.begin() as session:
        record, _ = owned_finding(session, who, finding_id)
        try:
            case = case_for(session, record, who.name)
        except NotRepeatable as exc:
            raise HTTPException(422, str(exc)) from exc
        result = {"case_id": case.id}
    api.store.audit(who.actor, "test.create", result["case_id"])
    return result


class VerifyInput(StrictModel):
    environment_id: str | None = None
    allow_writes: bool = False


@router.post("/findings/{finding_id}/verify", response_model=StartedRun, status_code=201)
def verify_finding(finding_id: str, body: VerifyInput, who: Auth):
    """Run the test of this finding. Passing resolves the finding, failing keeps it open."""
    with api.store.session.begin() as session:
        record, project = owned_finding(session, who, finding_id)
        try:
            case = case_for(session, record, who.name)
        except NotRepeatable as exc:
            raise HTTPException(422, str(exc)) from exc
        request = SavedTestsRequest(
            project_id=project.id, objective=f"Verify: {record.title}"[:2000],
            case_ids=[case.id], environment_id=body.environment_id,
            allow_writes=body.allow_writes, trigger="verification",
        )
    return start_tests(request, who, finding_id)


@router.get("/findings/{finding_id}/fix-context")
def fix_context(finding_id: str, who: Auth):
    """Everything a person or a coding agent needs to fix this defect, and nothing it must guess."""
    with api.store.session() as session:
        record, project = owned_finding(session, who, finding_id)
        case = session.scalar(select(Case).where(Case.finding_id == record.id).limit(1))
        data, code = record.data, None
        if case:
            try:
                code = python_code(case.title, SPEC.validate_python(case.spec),
                                   environments.site_root(project.url))
            except ValueError:
                code = None
        return {
            "finding_id": record.id, "title": record.title, "status": record.status,
            "severity": record.severity, "category": record.category, "basis": record.basis,
            "page_url": data.get("page_url"), "expected": data.get("expected"),
            "actual": data.get("actual"), "expectation_source": data.get("source"),
            "reproduction_steps": data.get("reproduction_steps", []),
            "verification": data.get("verification", {}), "confidence": data.get("confidence"),
            "evidence": [{key: item[key] for key in (
                "rule", "target", "detail", "help_url", "viewport", "validation_errors",
                "alert_messages", "status_messages", "http_errors", "page_errors",
            ) if item.get(key)} for item in data.get("evidence", [])],
            "regression_test": {"case_id": case.id, "version": case.version, "code": code}
            if case else None,
            "uncertainty": "The cause in the source code was not analysed. Only the behaviour "
                           "described above was observed.",
            "next_step": "Fix the cause, then run the test of this finding. It is resolved only "
                         "when that test passes.",
            "prompt": fix_prompt.build(session, project, [record], "detailed")[1],
        }


# Saved tests

class CaseView(StrictModel):
    id: str
    project_id: str
    title: str
    description: str
    kind: Literal["browser", "api", "form", "page"]
    feature: str
    priority: Priority
    risk: Risk
    tags: list[str]
    requirements: list[str]
    version: int
    status: CaseStatus
    status_reason: str
    origin: str
    finding_id: str | None
    hooks: Hooks
    suites: list[str]
    # Latest results, newest first.
    recent: list[ExecutionStatus]
    flaky: bool
    created_at: datetime
    updated_at: datetime


class CaseDetail(CaseView):
    spec: CaseSpec


class CaseVersionView(StrictModel):
    version: int
    note: str
    actor: str
    created_at: datetime
    spec: CaseSpec


class ExecutionView(StrictModel):
    id: str
    run_id: str
    case_id: str
    case_version: int
    title: str
    kind: str
    status: ExecutionStatus
    flaky: bool
    duration_ms: int
    detail: dict[str, Any]
    created_at: datetime


class HealingView(StrictModel):
    id: str
    case_id: str
    case_title: str
    case_version: int
    run_id: str
    step: int
    before: dict[str, Any]
    after: dict[str, Any]
    reason: str
    score: int
    status: Literal["proposed", "approved", "rejected", "outdated"]
    decided_by: str | None
    created_at: datetime


def owned_case(session: Session, who: api.Principal, case_id: str) -> Case:
    case = session.get(Case, case_id)
    if case is None:
        raise HTTPException(404, "Test not found")
    api.owned_project(session, who, case.project_id, "Test not found")
    return case


def case_views(session: Session, cases: list[Case]) -> list[dict]:
    ids = [case.id for case in cases]
    suites: dict[str, list[str]] = {}
    for case_id, suite_id in session.execute(
        select(SuiteCase.case_id, SuiteCase.suite_id).where(SuiteCase.case_id.in_(ids))
    ):
        suites.setdefault(case_id, []).append(suite_id)
    newest = func.row_number().over(
        partition_by=Execution.case_id, order_by=Execution.created_at.desc()).label("newest")
    ranked = select(Execution.case_id, Execution.status, Execution.flaky, newest).where(
        Execution.case_id.in_(ids)).subquery()
    recent: dict[str, list[tuple[str, bool]]] = {}
    for case_id, status, flaky in session.execute(
        select(ranked.c.case_id, ranked.c.status, ranked.c.flaky)
        .where(ranked.c.newest <= HISTORY).order_by(ranked.c.case_id, ranked.c.newest)
    ):
        recent.setdefault(case_id, []).append((status, flaky))
    return [{
        "id": case.id, "project_id": case.project_id, "title": case.title,
        "description": case.description, "kind": case.kind, "feature": case.feature,
        "priority": case.priority, "risk": case.risk, "tags": case.tags,
        "requirements": case.requirements, "version": case.version, "status": case.status,
        "status_reason": case.status_reason, "origin": case.origin, "finding_id": case.finding_id,
        "hooks": Hooks.model_validate(case.hooks or {}),
        "suites": suites.get(case.id, []),
        "recent": [status for status, _ in recent.get(case.id, [])],
        "flaky": any(flaky for _, flaky in recent.get(case.id, [])),
        "created_at": case.created_at, "updated_at": case.updated_at,
    } for case in cases]


def case_detail(session: Session, case: Case) -> dict:
    return {**case_views(session, [case])[0], "spec": case.spec}


@router.get("/projects/{project_id}/tests", response_model=list[CaseView])
def list_cases(
    project_id: str, who: Auth, status: CaseStatus | None = None, suite_id: str | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
):
    query = select(Case).where(Case.project_id == project_id).order_by(Case.updated_at.desc())
    if status:
        query = query.where(Case.status == status)
    if suite_id:
        query = query.join(SuiteCase).where(SuiteCase.suite_id == suite_id)
    if q:
        query = query.where(or_(Case.title.icontains(q, autoescape=True),
                                Case.feature.icontains(q, autoescape=True)))
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        return case_views(session, list(session.scalars(query.limit(MAX_CASES))))


@router.post("/projects/{project_id}/tests", response_model=CaseDetail, status_code=201)
def add_case(project_id: str, body: CaseInput, who: Auth):
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        check_room(session, project_id, 1)
        check_hooks(session, project_id, body.hooks)
        values = body.model_dump(exclude={"spec", "risk"})
        if not api.may(session, who, project, "approve"):
            values["status"] = "draft"
        risk = max_risk(body.risk or "read_only", spec_risk(body.spec))
        case = create_case(session, project_id, who.name, body.spec, risk=risk, **values)
        result = case_detail(session, case)
    api.store.audit(who.actor, "test.create", case.id)
    return result


def check_hooks(session: Session, project_id: str, hooks: Hooks | None) -> None:
    wanted = {*hooks.setup, *hooks.cleanup} if hooks else set()
    if wanted and set(session.scalars(select(Case.id).where(
        Case.id.in_(wanted), Case.project_id == project_id))) != wanted:
        raise HTTPException(422, "Some setup or cleanup tests do not belong to this project")


def check_room(session: Session, project_id: str, extra: int) -> None:
    count = session.scalar(select(func.count()).select_from(Case).where(Case.project_id == project_id))
    if (count or 0) + extra > MAX_CASES:
        raise HTTPException(422, f"A project can hold at most {MAX_CASES} saved tests")


@router.get("/tests/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, who: Auth):
    with api.store.session() as session:
        return case_detail(session, owned_case(session, who, case_id))


def change_spec(session: Session, case: Case, spec: AnySpec, actor: str, text: str) -> None:
    """Keep the previous version. The risk never drops without a person choosing it again."""
    case.version += 1
    case.spec, case.kind = spec.model_dump(mode="json"), spec.kind
    case.risk = max_risk(spec_risk(spec), "read_only")
    session.add(CaseVersion(case_id=case.id, version=case.version, spec=case.spec, note=text,
                            actor=actor))


@router.patch("/tests/{case_id}", response_model=CaseDetail)
def update_case(case_id: str, body: CaseUpdate, who: Auth):
    with api.store.session.begin() as session:
        case = owned_case(session, who, case_id)
        session.refresh(case, with_for_update=True)
        project = session.get(Project, case.project_id)
        assert project
        approver = api.may(session, who, project, "approve")
        if body.status and body.status != "draft" and not approver:
            raise HTTPException(403, "Your role cannot approve, reject or switch off tests")
        check_hooks(session, case.project_id, body.hooks)
        fields = body.model_dump(exclude_unset=True, exclude={"spec", "note", "risk"})
        for name, value in fields.items():
            if value is not None:
                setattr(case, name, value)
        if body.spec and body.spec.model_dump(mode="json") != case.spec:
            change_spec(session, case, body.spec, who.name, body.note or "Edited")
        if body.risk:
            case.risk = max_risk(body.risk, spec_risk(SPEC.validate_python(case.spec)))
        if not approver:
            # Otherwise an approved test could be weakened without anyone noticing.
            case.status = "draft"
        case.updated_at = now()
        session.flush()
        result = case_detail(session, case)
    api.store.audit(who.actor, f"test.{body.status}" if body.status else "test.update", case_id)
    return result


@router.delete("/tests/{case_id}")
def delete_case(case_id: str, who: Auth):
    """Remove a test with its versions and results. Its finding stays."""
    with api.store.session.begin() as session:
        case = owned_case(session, who, case_id)
        for table in (HealingEvent, Execution, SuiteCase, CaseVersion):
            session.execute(delete(table).where(table.case_id == case_id))
        session.delete(case)
    shutil.rmtree(api.settings.artifact_dir.resolve() / "baselines" / case_id, ignore_errors=True)
    api.store.audit(who.actor, "test.delete", case_id)
    return {"status": "deleted"}


@router.get("/tests/{case_id}/versions", response_model=list[CaseVersionView])
def case_versions(case_id: str, who: Auth):
    with api.store.session() as session:
        owned_case(session, who, case_id)
        rows = session.scalars(select(CaseVersion).where(CaseVersion.case_id == case_id)
                               .order_by(CaseVersion.version.desc()).limit(100))
        return [{"version": r.version, "note": r.note, "actor": r.actor,
                 "created_at": r.created_at, "spec": r.spec} for r in rows]


@router.post("/tests/{case_id}/versions/{version}/restore", response_model=CaseDetail)
def restore_version(case_id: str, version: int, who: Auth):
    with api.store.session.begin() as session:
        case = owned_case(session, who, case_id)
        row = session.scalar(select(CaseVersion).where(
            CaseVersion.case_id == case_id, CaseVersion.version == version))
        if row is None:
            raise HTTPException(404, "Version not found")
        change_spec(session, case, SPEC.validate_python(row.spec), who.name,
                    f"Restored version {version}")
        project = session.get(Project, case.project_id)
        assert project
        if not api.may(session, who, project, "approve"):
            case.status = "draft"
        case.updated_at = now()
        session.flush()
        result = case_detail(session, case)
    api.store.audit(who.actor, "test.restore", case_id)
    return result


@router.get("/tests/{case_id}/code")
def case_code(case_id: str, who: Auth):
    with api.store.session() as session:
        case = owned_case(session, who, case_id)
        project = session.get(Project, case.project_id)
        assert project
        try:
            code = python_code(case.title, SPEC.validate_python(case.spec),
                               environments.site_root(project.url))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        name = re.sub(r"[^a-z0-9]+", "_", case.title.lower()).strip("_")[:60] or "case"
    return {"file": f"test_{name}.py", "code": code}


def execution_view(row: Execution, title: str, kind: str) -> dict:
    return {"id": row.id, "run_id": row.run_id, "case_id": row.case_id, "title": title,
            "case_version": row.case_version, "kind": kind, "status": row.status,
            "flaky": row.flaky, "duration_ms": row.duration_ms, "detail": row.detail,
            "created_at": row.created_at}


@router.get("/tests/{case_id}/results", response_model=list[ExecutionView])
def case_results(case_id: str, who: Auth, limit: Annotated[int, Query(ge=1, le=100)] = 30):
    with api.store.session() as session:
        case = owned_case(session, who, case_id)
        rows = session.scalars(select(Execution).where(Execution.case_id == case_id)
                               .order_by(Execution.created_at.desc()).limit(limit))
        return [execution_view(row, case.title, case.kind) for row in rows]


@router.delete("/tests/{case_id}/pictures")
def reset_pictures(case_id: str, who: Auth):
    """Forget the saved pictures. The next run saves how the page looks then."""
    with api.store.session() as session:
        owned_case(session, who, case_id)
    shutil.rmtree(api.settings.artifact_dir.resolve() / "baselines" / case_id, ignore_errors=True)
    api.store.audit(who.actor, "test.reset_pictures", case_id)
    return {"status": "deleted"}


# Healing

@router.get("/projects/{project_id}/healing", response_model=list[HealingView])
def healing(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        rows = session.execute(
            select(HealingEvent, Case).join(Case).where(Case.project_id == project_id)
            .order_by(HealingEvent.created_at.desc()).limit(200))
        return [healing_view(event, case) for event, case in rows]


def healing_view(event: HealingEvent, case: Case) -> dict:
    status = event.status
    if status == "proposed" and event.case_version != case.version:
        status = "outdated"
    return {"id": event.id, "case_id": case.id, "case_title": case.title,
            "case_version": event.case_version, "run_id": event.run_id, "step": event.step,
            "before": event.before, "after": event.after, "reason": event.reason,
            "score": event.score, "status": status, "decided_by": event.decided_by,
            "created_at": event.created_at}


class HealingDecision(StrictModel):
    approve: bool


@router.post("/healing/{event_id}/decision", response_model=HealingView)
def decide_healing(event_id: str, body: HealingDecision, who: Auth):
    """Approval changes only which element one step uses, as a new version of the test."""
    with api.store.session.begin() as session:
        event = session.get(HealingEvent, event_id, with_for_update=True)
        if event is None:
            raise HTTPException(404, "Proposed change not found")
        case = owned_case(session, who, event.case_id)
        if event.status != "proposed":
            raise HTTPException(409, "This change has already been decided")
        if body.approve:
            if event.case_version != case.version:
                raise HTTPException(409, "The test changed since then. Run it again first")
            steps = [dict(step) for step in case.spec["steps"]]
            if steps[event.step]["target"] != event.before:
                raise HTTPException(409, "The test changed since then. Run it again first")
            steps[event.step].update(target=event.after, fingerprint=None)
            risk = case.risk
            change_spec(session, case, SPEC.validate_python({**case.spec, "steps": steps}),
                        who.name, event.reason)
            case.risk = max_risk(risk, case.risk)  # type: ignore[arg-type]
            case.updated_at = now()
            # Other proposals from the same version still fit; only this step changed.
            for other in session.scalars(select(HealingEvent).where(
                HealingEvent.case_id == case.id, HealingEvent.status == "proposed",
                HealingEvent.id != event.id, HealingEvent.case_version == case.version - 1,
            )):
                other.case_version = case.version
            event.case_version = case.version
        event.status = "approved" if body.approve else "rejected"
        event.decided_by = who.name
        result = healing_view(event, case)
    api.store.audit(who.actor, f"healing.{event.status}", event_id)
    return result


# Suites

class SuiteInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    category: SuiteCategory = "regression"
    description: str = Field(default="", max_length=1000)
    case_ids: list[str] = Field(default_factory=list, max_length=200)
    # Run once for each run of this suite, around all of its tests.
    hooks: Hooks = Field(default_factory=Hooks)


class SuiteView(StrictModel):
    id: str
    project_id: str
    name: str
    category: SuiteCategory
    description: str
    case_ids: list[str]
    hooks: Hooks
    created_at: datetime


class SuiteRun(StrictModel):
    id: str
    status: str
    tests: dict[str, int] | None
    created_at: datetime


class SuiteOverview(SuiteView):
    project_name: str
    # Approved tests. Only these run.
    ready: int
    last_run: SuiteRun | None


def suite_view(session: Session, suite: Suite) -> dict:
    return {"id": suite.id, "project_id": suite.project_id, "name": suite.name,
            "category": suite.category, "description": suite.description,
            "created_at": suite.created_at, "hooks": Hooks.model_validate(suite.hooks or {}),
            "case_ids": list(session.scalars(select(SuiteCase.case_id).where(
                SuiteCase.suite_id == suite.id).order_by(SuiteCase.position)))}


def owned_suite(session: Session, who: api.Principal, suite_id: str) -> Suite:
    suite = session.get(Suite, suite_id)
    if suite is None:
        raise HTTPException(404, "Suite not found")
    api.owned_project(session, who, suite.project_id, "Suite not found")
    return suite


def fill_suite(session: Session, suite: Suite, case_ids: list[str]) -> None:
    wanted = list(dict.fromkeys(case_ids))
    known = set(session.scalars(select(Case.id).where(
        Case.id.in_(wanted), Case.project_id == suite.project_id)))
    if known != set(wanted):
        raise HTTPException(422, "Some of these tests do not belong to this project")
    session.execute(delete(SuiteCase).where(SuiteCase.suite_id == suite.id))
    session.add_all(SuiteCase(suite_id=suite.id, case_id=case_id, position=position)
                    for position, case_id in enumerate(wanted))
    session.flush()


@router.get("/suites", response_model=list[SuiteOverview])
def all_suites(who: Auth):
    """The suites of every project that this person can see, with how each did last."""
    query = api.visible_projects(
        select(Suite, Project.name).join(Project, Project.id == Suite.project_id)
        .order_by(Project.name, Suite.name).limit(500), who)
    with api.store.session() as session:
        found = []
        for suite, project_name in session.execute(query):
            run = session.scalar(select(Run).where(
                Run.project_id == suite.project_id,
                Run.request["suite_id"].as_string() == suite.id,
            ).order_by(Run.created_at.desc()).limit(1))
            ready = session.scalar(select(func.count()).select_from(SuiteCase).join(Case).where(
                SuiteCase.suite_id == suite.id, Case.status == "approved"))
            found.append({
                **suite_view(session, suite), "project_name": project_name, "ready": ready or 0,
                "last_run": run and {"id": run.id, "status": run.status,
                                     "tests": run.summary.get("tests"),
                                     "created_at": run.created_at}})
        return found


@router.get("/projects/{project_id}/suites", response_model=list[SuiteView])
def suites(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        rows = session.scalars(select(Suite).where(Suite.project_id == project_id)
                               .order_by(Suite.name))
        return [suite_view(session, suite) for suite in rows]


@router.post("/projects/{project_id}/suites", response_model=SuiteView, status_code=201)
def add_suite(project_id: str, body: SuiteInput, who: Auth):
    try:
        with api.store.session.begin() as session:
            api.owned_project(session, who, project_id)
            check_hooks(session, project_id, body.hooks)
            suite = Suite(project_id=project_id, **body.model_dump(exclude={"case_ids"}))
            session.add(suite)
            session.flush()
            fill_suite(session, suite, body.case_ids)
            result = suite_view(session, suite)
    except IntegrityError as exc:
        raise HTTPException(409, "A suite with this name already exists") from exc
    api.store.audit(who.actor, "suite.create", suite.id)
    return result


@router.put("/suites/{suite_id}", response_model=SuiteView)
def update_suite(suite_id: str, body: SuiteInput, who: Auth):
    try:
        with api.store.session.begin() as session:
            suite = owned_suite(session, who, suite_id)
            suite.name, suite.category = body.name, body.category
            suite.description = body.description
            check_hooks(session, suite.project_id, body.hooks)
            suite.hooks = body.hooks.model_dump()
            fill_suite(session, suite, body.case_ids)
            result = suite_view(session, suite)
    except IntegrityError as exc:
        raise HTTPException(409, "A suite with this name already exists") from exc
    api.store.audit(who.actor, "suite.update", suite_id)
    return result


@router.delete("/suites/{suite_id}")
def delete_suite(suite_id: str, who: Auth):
    """Remove the suite. Its tests stay."""
    with api.store.session.begin() as session:
        suite = owned_suite(session, who, suite_id)
        not_scheduled(session, Schedule.suite_id, suite_id)
        session.execute(delete(SuiteCase).where(SuiteCase.suite_id == suite_id))
        session.delete(suite)
    api.store.audit(who.actor, "suite.delete", suite_id)
    return {"status": "deleted"}


def not_scheduled(session: Session, column, value: str) -> None:
    """A schedule must not silently start to test something else."""
    if name := session.scalar(select(Schedule.name).where(column == value).limit(1)):
        raise HTTPException(409, f"The schedule {name} uses this. Change the schedule first")


# Running saved tests

@router.post("/test-runs", response_model=StartedRun, status_code=201)
def run_tests(body: SavedTestsRequest, who: Auth):
    # Only the service itself may say that a schedule or a verification started a run.
    trigger = body.trigger if body.trigger in {"manual", "api"} else "manual"
    return start_tests(body.model_copy(update={"trigger": trigger}), who)


def start_tests(
    body: SavedTestsRequest, who: api.Principal, finding_id: str | None = None,
) -> dict:
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, body.project_id)
        api.check_active_runs(session, who, project)
        if body.suite_id and owned_suite(session, who, body.suite_id).project_id != project.id:
            raise HTTPException(404, "Suite not found")
        api.check_environment(session, who, project, body.environment_id)
        try:
            run_id = launch.start_tests(session, api.settings, project, body).id
            if finding_id:
                session.get_one(FindingRecord, finding_id).verify_run_id = run_id
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    api.store.audit(who.actor, "run.create", run_id)
    publish_pending(api.store, api.queue)
    return {"run_id": run_id, "status": "queued"}


@router.post("/journeys", response_model=StartedRun, status_code=201)
def start_journey(body: JourneyRequest, who: Auth):
    """Let an AI model try to reach a goal. The way becomes a draft test."""
    cost = body.budget.max_cost_usd
    if Decimal(str(cost)) > api.settings.max_authorized_run_cost_usd:
        raise HTTPException(422, "Run cost limit exceeds the operator-authorized maximum")
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, body.project_id)
        api.check_active_runs(session, who, project)
        api.check_environment(session, who, project, body.environment_id)
        try:
            access.check_spending(session, project, cost)
            run_id = launch.start_journey(session, api.configured(), project, body).id
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    api.store.audit(who.actor, "run.create", run_id)
    publish_pending(api.store, api.queue)
    return {"run_id": run_id, "status": "queued"}


class RunAgainInput(StrictModel):
    # Only the tests that did not pass.
    failed_only: bool = False


@router.post("/runs/{run_id}/again", response_model=StartedRun, status_code=201)
def run_again(run_id: str, body: RunAgainInput, who: Auth):
    """Start a new run with the same settings. The old run and its results stay."""
    with api.store.session() as session:
        run = api.owned_run(session, who, run_id)
        if run.status in STREAMING:
            raise HTTPException(409, "This run has not ended yet")
        request = dict(run.request)
        failed = list(session.scalars(select(Execution.case_id).where(
            Execution.run_id == run_id, Execution.status != "passed")))
    if request.get("kind") == "journey":
        return start_journey(JourneyRequest.model_validate(request), who)
    if request.get("kind") != "tests":
        return {"run_id": api.create_run(RunRequest.model_validate(request), who).id,
                "status": "queued"}
    if body.failed_only:
        if not failed:
            raise HTTPException(422, "Every test of this run passed")
        request |= {"case_ids": failed}
    return start_tests(SavedTestsRequest.model_validate({**request, "trigger": "manual"}), who)


class RunInputView(StrictModel):
    id: str
    title: str
    expires_at: datetime


class RunInputAnswer(StrictModel):
    value: str = Field(min_length=1, max_length=200)


@router.get("/runs/{run_id}/inputs", response_model=list[RunInputView])
def run_inputs(run_id: str, who: Auth):
    """What the run is waiting for. Answers are never returned."""
    with api.store.session() as session:
        api.owned_run(session, who, run_id)
        rows = session.scalars(select(RunInput).where(
            RunInput.run_id == run_id, RunInput.status == "waiting", RunInput.expires_at > now(),
            RunInput.title != sign_in.QUESTION))
        return [{"id": r.id, "title": r.title, "expires_at": r.expires_at} for r in rows]


@router.post("/runs/{run_id}/inputs/{input_id}")
def answer_input(run_id: str, input_id: str, body: RunInputAnswer, who: Auth):
    """Give a one-time code. It is stored encrypted until the run reads it, then erased."""
    with api.store.session.begin() as session:
        api.owned_run(session, who, run_id)
        mine = select(RunInput).where(RunInput.id == input_id, RunInput.run_id == run_id)
        if session.scalar(mine) is None:
            raise HTTPException(404, "Question not found")
        row = session.scalar(mine.where(
            RunInput.status == "waiting", RunInput.expires_at > now()).with_for_update())
        if row is None:
            raise HTTPException(409, "The run no longer waits for this")
        row.value = state_cipher(api.settings).encrypt(body.value.strip().encode()).decode()
        row.status = "given"
    api.store.audit(who.actor, "run.input", run_id)
    return {"status": "given"}


class SignInInput(StrictModel):
    hands: list[sign_in.Hand] = Field(min_length=1, max_length=50)


@router.post("/runs/{run_id}/sign-in")
def use_browser(run_id: str, body: SignInInput, who: Auth):
    """Clicks and keys for the browser of a run that waits for a sign-in. Stored encrypted until
    the browser has them."""
    with api.store.session() as session:
        run = api.owned_run(session, who, run_id)
        project = session.get(Project, run.project_id)
        assert project
        may_keep = api.may(session, who, project, "configure")
    for hand in body.hands:
        if isinstance(hand, sign_in.Finish):
            hand.keep = hand.keep and may_keep
            api.store.audit(who.actor, f"run.sign_in.{hand.type}", run_id)
    if not sign_in.put(api.store, api.settings, run_id, body.hands):
        raise HTTPException(409, "The run does not wait for a sign-in")
    return {"status": "given"}


def run_rows(session: Session, run_id: str) -> list[dict]:
    rows = session.execute(select(Execution, Case).join(Case).where(Execution.run_id == run_id)
                           .order_by(Execution.created_at))
    return [execution_view(row, case.title, case.kind) for row, case in rows]


@router.get("/runs/{run_id}/tests", response_model=list[ExecutionView])
def run_results(run_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_run(session, who, run_id)
        return run_rows(session, run_id)


@router.get("/runs/{run_id}/export/{kind}")
def export_run(run_id: str, kind: Literal["junit", "markdown", "json"], who: Auth):
    """Results for CI systems and reports."""
    with api.store.session() as session:
        run = api.owned_run(session, who, run_id)
        api.store.audit(who.actor, "run.export", run_id)
        rows = [{**row, "reason": row["detail"].get("reason")} for row in run_rows(session, run_id)]
        found = session.scalars(select(FindingRecord).where(FindingRecord.last_run_id == run_id))
        defects = [{"id": f.id, "title": f.title, "severity": f.severity, "status": f.status,
                    "category": f.category} for f in found]
        name = run.request["objective"]
        if kind == "junit":
            if not rows:
                # A scan has findings instead of tests. CI systems still need something to show.
                rows = [{"title": item["title"], "kind": "scan", "duration_ms": 0,
                         "status": "failed" if item["status"] in {"verified", "reopened"}
                         else "skipped", "reason": f"{item['severity']} finding, {item['status']}"}
                        for item in defects] or [{
                            "title": name, "kind": "scan", "duration_ms": 0, "reason": run.status,
                            "status": "passed" if run.status in FINISHED else "blocked"}]
            return Response(junit(name, rows), media_type="application/xml")
        if kind == "markdown":
            return Response(markdown(name, {"status": run.status, **run.report}, rows, defects),
                            media_type="text/markdown")
        return {"run_id": run.id, "status": run.status, "objective": name,
                "tests": run.report.get("tests"), "findings": defects,
                "results": [{key: row[key] for key in (
                    "case_id", "title", "kind", "status", "flaky", "duration_ms", "reason")}
                    for row in rows]}


# Environments

class EnvironmentView(StrictModel):
    id: str
    project_id: str
    name: str
    kind: EnvironmentKind
    base_url: str
    api_url: str | None
    variables: dict[str, str]
    # Names only. Saved values never leave the server.
    secret_names: list[str]
    allow_writes: bool
    restricted: bool
    hooks: Hooks
    inbox: InboxInput
    logins: list[Login]
    created_at: datetime


def environment_view(row: Environment) -> dict:
    return {**{name: getattr(row, name) for name in EnvironmentView.model_fields},
            "hooks": Hooks.model_validate(row.hooks or {}),
            "inbox": InboxInput.model_validate(row.inbox or {}),
            "logins": [Login.model_validate(item) for item in row.logins or []]}


def owned_environment(session: Session, who: api.Principal, environment_id: str) -> Environment:
    row = session.get(Environment, environment_id)
    if row is None:
        raise HTTPException(404, "Environment not found")
    api.owned_project(session, who, row.project_id, "Environment not found")
    return row


def store_environment(
    session: Session, project: Project, body: EnvironmentInput, row: Environment | None = None,
) -> dict:
    check_hooks(session, project.id, body.hooks)
    check_hooks(session, project.id,
                Hooks(setup=[one.case_id for one in body.logins if one.case_id][:10]))
    try:
        return environment_view(environments.save(session, api.settings, project, body, row))
    except IntegrityError as exc:
        raise HTTPException(409, "An environment with this name already exists") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/projects/{project_id}/environments", response_model=list[EnvironmentView])
def list_environments(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        return [environment_view(row) for row in session.scalars(
            select(Environment).where(Environment.project_id == project_id)
            .order_by(Environment.name))]


@router.post("/projects/{project_id}/environments", response_model=EnvironmentView, status_code=201)
def add_environment(project_id: str, body: EnvironmentInput, who: Auth):
    with api.store.session.begin() as session:
        result = store_environment(session, api.owned_project(session, who, project_id), body)
    api.store.audit(who.actor, "environment.create", result["id"])
    return result


@router.put("/environments/{environment_id}", response_model=EnvironmentView)
def update_environment(environment_id: str, body: EnvironmentInput, who: Auth):
    with api.store.session.begin() as session:
        row = owned_environment(session, who, environment_id)
        project = session.get(Project, row.project_id)
        assert project
        result = store_environment(session, project, body, row)
    api.store.audit(who.actor, "environment.update", environment_id)
    return result


@router.delete("/environments/{environment_id}")
def delete_environment(environment_id: str, who: Auth):
    with api.store.session.begin() as session:
        row = owned_environment(session, who, environment_id)
        not_scheduled(session, Schedule.environment_id, environment_id)
        session.delete(row)
    api.store.audit(who.actor, "environment.delete", environment_id)
    return {"status": "deleted"}


# API contracts

class ContractChange(StrictModel):
    severity: Literal["breaking", "compatible"]
    where: str
    message: str


class ContractView(StrictModel):
    id: str
    project_id: str
    name: str
    version: int
    title: str
    api_version: str
    operations: int
    # Differences from the version before this one.
    changes: list[ContractChange]
    created_at: datetime


class ContractInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=3_000_000)


def contract_view(row: ApiContract) -> dict:
    info = row.document.get("info") or {}
    return {"id": row.id, "project_id": row.project_id, "name": row.name, "version": row.version,
            "title": str(info.get("title") or row.name), "api_version": str(info.get("version") or ""),
            "operations": len(operations(row.document)), "changes": row.changes,
            "created_at": row.created_at}


@router.get("/projects/{project_id}/contracts", response_model=list[ContractView])
def contracts(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        return [contract_view(row) for row in session.scalars(
            select(ApiContract).where(ApiContract.project_id == project_id)
            .order_by(ApiContract.name, ApiContract.version.desc()).limit(100))]


@router.post("/projects/{project_id}/contracts", response_model=ContractView, status_code=201)
def add_contract(project_id: str, body: ContractInput, who: Auth):
    """Save a specification. The same name with other content becomes the next version."""
    try:
        document = parse(body.content)
    except ContractError as exc:
        raise HTTPException(422, str(exc)) from exc
    fingerprint = content_hash(document)
    with api.store.session.begin() as session:
        api.owned_project(session, who, project_id)
        latest = session.scalar(select(ApiContract).where(
            ApiContract.project_id == project_id, ApiContract.name == body.name,
        ).order_by(ApiContract.version.desc()).limit(1))
        if latest and latest.content_hash == fingerprint:
            return contract_view(latest)
        row = ApiContract(
            project_id=project_id, name=body.name, version=latest.version + 1 if latest else 1,
            content_hash=fingerprint, document=document,
            changes=compare(latest.document, document) if latest else [],
        )
        session.add(row)
        session.flush()
        result = contract_view(row)
    api.store.audit(who.actor, "contract.create", result["id"])
    return result


def owned_contract(session: Session, who: api.Principal, contract_id: str) -> ApiContract:
    row = session.get(ApiContract, contract_id)
    if row is None:
        raise HTTPException(404, "Specification not found")
    api.owned_project(session, who, row.project_id, "Specification not found")
    return row


class GeneratedTests(StrictModel):
    created: int
    updated: int
    unchanged: int
    need_approval: int
    case_ids: list[str]


@router.post("/contracts/{contract_id}/tests", response_model=GeneratedTests)
def generate_contract_tests(contract_id: str, who: Auth):
    """Make or refresh tests from a specification. Tests that change data wait for approval."""
    counts = {"created": 0, "updated": 0, "unchanged": 0, "need_approval": 0}
    case_ids: list[str] = []
    with api.store.session.begin() as session:
        row = owned_contract(session, who, contract_id)
        made = generate_tests(row.document, row.name)
        known = {case.origin_ref: case for case in session.scalars(select(Case).where(
            Case.project_id == row.project_id, Case.origin == "contract",
            Case.origin_ref.in_([item["key"] for item in made])))}
        check_room(session, row.project_id, len(made) - len(known))
        for item in made:
            spec: AnySpec = item["spec"]
            risk = spec_risk(spec)
            reason = (f"Set a value for {', '.join(item['needs'])} in an environment, then approve"
                      if item["needs"] else "This test changes data" if risk != "read_only" else "")
            case = known.get(item["key"])
            if case is None:
                case = create_case(
                    session, row.project_id, who.name, spec, title=item["title"],
                    feature=item["feature"][:120], priority=item["priority"], origin="contract",
                    origin_ref=item["key"], tags=["api", item["category"]],
                    status="draft" if reason else "approved", status_reason=reason,
                    note=f"Made from {row.name} version {row.version}",
                )
                counts["created"] += 1
            elif case.spec != spec.model_dump(mode="json"):
                change_spec(session, case, spec, who.name,
                            f"Updated from {row.name} version {row.version}")
                case.updated_at = now()
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1
            counts["need_approval"] += case.status == "draft"
            case_ids.append(case.id)
    api.store.audit(who.actor, "contract.generate_tests", contract_id)
    return {**counts, "case_ids": case_ids}


@router.delete("/contracts/{contract_id}")
def delete_contract(contract_id: str, who: Auth):
    """Remove one saved version. Tests made from it stay."""
    with api.store.session.begin() as session:
        session.delete(owned_contract(session, who, contract_id))
    api.store.audit(who.actor, "contract.delete", contract_id)
    return {"status": "deleted"}
