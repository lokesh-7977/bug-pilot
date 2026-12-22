import asyncio
import base64
import hashlib
import json
import secrets
import time
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Lock
from typing import Annotated, Any, Literal, cast

from bugpilot_core import access
from bugpilot_core.approvals import decide, proposal
from bugpilot_core.config import Settings
from bugpilot_core.contracts import (
    Budget,
    Dataset,
    FindingReview,
    FormInfo,
    ProjectInput,
    ProjectView,
    RunRequest,
    RunView,
    StrictModel,
)
from bugpilot_core.database import (
    Approval,
    Dispatch,
    Environment,
    Event,
    FindingRecord,
    Project,
    Run,
    Store,
    User,
    Workspace,
)
from bugpilot_core.deletion import ProjectBusy, delete_project
from bugpilot_core.environments import site_root
from bugpilot_core.finding_store import note as note_finding
from bugpilot_core.github import execute_issue
from bugpilot_core.knowledge import ingest as ingest_knowledge
from bugpilot_core.knowledge import remove_source, retrieve
from bugpilot_core.knowledge import sources as knowledge_sources
from bugpilot_core.knowledge_records import sync as sync_knowledge
from bugpilot_core.lifecycle import (
    HANDS_NAME,
    LIVE_NAME,
    LIVE_PAUSE,
    STREAMING,
    WATCHABLE,
    WATCHED_NAME,
    publish_pending,
    transition,
)
from bugpilot_core.metrics import summarize
from bugpilot_core.security import check_url
from bugpilot_core.sessions import (
    MAX_STATE_BYTES,
    delete_storage_state,
    list_storage_states,
    load_storage_state,
    save_storage_state,
)
from bugpilot_evals.jobs import History, Job
from celery import Celery
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, field_validator
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ApiException
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bugpilot_api.views import (
    AppMap,
    ApprovalView,
    AuditReport,
    Capabilities,
    CoverageReport,
    FindingSummary,
    KnowledgeMatches,
    KnowledgeSource,
    MetricsSummary,
    MeView,
    ReviewedFinding,
    RunReport,
    RunStatus,
    RunSummary,
    SavedSession,
    ScenarioResult,
    SystemStatus,
    UserView,
)

settings = Settings()
store = Store(settings.database_url)
queue = Celery("bugpilot-api", broker=settings.redis_url)
queue.conf.broker_connection_timeout = 3
app = FastAPI(title="BugPilot API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.web_origin],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
)
bearer = HTTPBearer(auto_error=False)


class ProposalInput(StrictModel):
    repository: str


class DecisionInput(StrictModel):
    digest: str
    approve: bool


class KnowledgeInput(StrictModel):
    source: str
    content: str


class SessionInput(StrictModel):
    storage_state: dict

    @field_validator("storage_state")
    @classmethod
    def bounded_storage_state(cls, value: dict) -> dict:
        if len(json.dumps(value, separators=(",", ":")).encode("utf-8")) > MAX_STATE_BYTES:
            raise ValueError(f"Storage state exceeds {MAX_STATE_BYTES} bytes")
        return value


class TokenInput(StrictModel):
    expires_in_days: int = Field(default=90, ge=1, le=365)


class UserInput(TokenInput):
    name: str = Field(min_length=1, max_length=100)


class ProjectUpdate(StrictModel):
    name: str = Field(min_length=1, max_length=100)


class ProjectMove(StrictModel):
    workspace_id: str | None


@dataclass(frozen=True)
class Principal:
    """The operator (API_TOKEN) sees everything; others their own and their workspaces' projects."""
    id: str | None
    name: str
    # What the requested function needs. Checked together with the role in the project.
    need: access.Permission = "view"

    @property
    def operator(self) -> bool:
        return self.id is None

    @property
    def actor(self) -> str:
        return self.id or "operator"


class RateLimiter:
    """Fixed one-minute windows, kept in this process."""
    def __init__(self) -> None:
        self.lock, self.window = Lock(), 0
        self.counts: dict[str, int] = {}

    def allow(self, key: str, limit: int) -> bool:
        window = int(time.monotonic() // 60)
        with self.lock:
            if window != self.window:
                self.window, self.counts = window, {}
            self.counts[key] = self.counts.get(key, 0) + 1
            return limit <= 0 or self.counts[key] <= limit


limiter = RateLimiter()


def limited(principal: Principal) -> Principal:
    if not limiter.allow(principal.actor, settings.api_requests_per_minute):
        raise HTTPException(429, "Too many requests. Wait a minute, then try again.", headers={"Retry-After": "60"})
    return principal


def token_hash(token: str) -> str:
    # Tokens carry 256 random bits, so a fast unsalted hash is sufficient.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def authorize(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    function = request.scope.get("endpoint")
    need = access.needed(getattr(function, "__name__", ""), request.method)
    if len(settings.api_token) < 32:
        raise HTTPException(503, "Configure an API_TOKEN with at least 32 characters")
    if credentials is None:
        raise HTTPException(401, "Unauthorized")
    supplied = credentials.credentials
    if secrets.compare_digest(supplied.encode("utf-8"), settings.api_token.encode("utf-8")):
        return limited(Principal(id=None, name="operator", need=need))
    with store.session() as session:
        user = session.scalar(
            select(User).where(
                User.token_hash == token_hash(supplied), User.active,
                or_(User.token_expires_at.is_(None), User.token_expires_at > datetime.now(UTC)),
            )
        )
    if user is None:
        raise HTTPException(401, "Unauthorized")
    return limited(Principal(id=user.id, name=user.name, need=need))


def authorize_operator(who: Annotated[Principal, Depends(authorize)]) -> Principal:
    if not who.operator:
        raise HTTPException(403, "Only the operator can perform this action")
    return who


Auth = Annotated[Principal, Depends(authorize)]
Operator = Annotated[Principal, Depends(authorize_operator)]


def owned_project(
    session: Session, who: Principal, project_id: str, missing: str = "Project not found",
) -> Project:
    """Other users' projects are reported as missing, so their existence is not disclosed."""
    project = session.get(Project, project_id)
    role = access.project_role(session, who.id, project) if project else None
    if project is None or role is None:
        raise HTTPException(404, missing)
    if who.need not in access.GRANTS[role]:
        raise HTTPException(
            403, f"Your role in this workspace is {access.NAMES[role]}, which does not allow this")
    access.audited.set((project.id, project.workspace_id))
    return project


def may(session: Session, who: Principal, project: Project, permission: access.Permission) -> bool:
    role = access.project_role(session, who.id, project)
    return role is not None and permission in access.GRANTS[role]


def owned_run(session: Session, who: Principal, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    owned_project(session, who, run.project_id, "Run not found")
    return run


def visible_projects(query: Select, who: Principal) -> Select:
    """Limit a query that already joins Project to the projects this caller may see."""
    return query.where(access.visible(who.id))


def check_environment(
    session: Session, who: Principal, project: Project, environment_id: str | None = None,
) -> None:
    """Every way of starting a run asks here whether this person may use the environment."""
    if may(session, who, project, "configure"):
        return
    rows = session.scalars(select(Environment).where(
        Environment.project_id == project.id, Environment.restricted))
    for row in rows:
        # Without an environment, runs go to the project address, which may be the restricted one.
        same_site = environment_id is None and site_root(row.base_url) == site_root(project.url)
        if row.id == environment_id or same_site:
            raise HTTPException(403, f"Only administrators may start runs in {row.name}")


def check_active_runs(session: Session, who: Principal, project: Project) -> None:
    if who.operator:
        return
    # Lock the row that the limit belongs to, so concurrent requests cannot both pass it.
    if project.workspace_id:
        workspace = session.get(Workspace, project.workspace_id, with_for_update=True)
        assert workspace
        limit, same = workspace.max_active_runs, Project.workspace_id == workspace.id
    else:
        session.scalar(select(User).where(User.id == who.id).with_for_update())
        limit = settings.max_active_runs_per_user
        same = and_(Project.owner_id == who.id, Project.workspace_id.is_(None))
    active = session.scalar(select(func.count()).select_from(Run).join(Project)
                            .where(same, Run.status.in_(STREAMING)))
    if (active or 0) >= limit:
        raise HTTPException(429, "Too many active runs; wait for one to finish")


@app.get("/health")
def health():
    return {"status": "ok", "release": "local-preview"}


def probe() -> dict[str, bool]:
    checks = {"database": False, "queue": False, "vector_store": False}
    try:
        with store.engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        checks["database"] = True
    except Exception:
        pass
    try:
        connection = queue.connection_for_read()
        try:
            connection.ensure_connection(max_retries=0)
            checks["queue"] = True
        finally:
            connection.release()
    except Exception:
        pass
    client = None
    try:
        client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key or None,
            timeout=2,
        )
        client.get_collections()
        checks["vector_store"] = True
    except Exception:
        pass
    finally:
        if client is not None:
            client.close()
    return checks


@app.get("/ready")
def ready():
    checks = probe()
    if not all(checks.values()):
        raise HTTPException(503, {"status": "not_ready", "checks": checks})
    return {"status": "ready", "checks": checks}


@app.get("/projects", response_model=list[ProjectView])
def projects(who: Auth):
    with store.session() as session:
        return [project_view(session, who, row)
                for row in session.scalars(visible_projects(select(Project), who))]


def project_view(session: Session, who: Principal, project: Project) -> ProjectView:
    workspace = session.get(Workspace, project.workspace_id) if project.workspace_id else None
    return ProjectView(
        id=project.id, name=project.name, url=project.url, workspace_id=project.workspace_id,
        workspace_name=workspace.name if workspace else None,
        role=cast(Any, access.project_role(session, who.id, project)))


@app.get("/projects/{project_id}", response_model=ProjectView)
def get_project(project_id: str, who: Auth):
    with store.session() as session:
        return project_view(session, who, owned_project(session, who, project_id))


@app.patch("/projects/{project_id}", response_model=ProjectView)
def rename_project(project_id: str, body: ProjectUpdate, who: Auth):
    with store.session.begin() as session:
        project = owned_project(session, who, project_id)
        project.name = body.name
        result = project_view(session, who, project)
    store.audit(who.actor, "project.rename", project_id)
    return result


@app.post("/projects/{project_id}/workspace", response_model=ProjectView)
def move_project(project_id: str, body: ProjectMove, who: Auth):
    """Share a project in a workspace, or make it personal again."""
    with store.session.begin() as session:
        project = owned_project(session, who, project_id)
        check_target(session, who, body.workspace_id)
        previous, project.workspace_id = project.workspace_id, body.workspace_id
        if body.workspace_id is None:
            project.owner_id = who.id
        session.flush()
        result = project_view(session, who, project)
    # Both teams find it in their log.
    for workspace_id in {previous, body.workspace_id} - {None} or {None}:
        access.audited.set((project_id, workspace_id))
        store.audit(who.actor, "project.move", project_id)
    return result


def check_target(session: Session, who: Principal, workspace_id: str | None) -> None:
    """Adding a project to a workspace needs a role that may configure it."""
    if workspace_id is None:
        return
    role = access.member_role(session, who.id, workspace_id)
    if role is None or session.get(Workspace, workspace_id) is None:
        raise HTTPException(404, "Workspace not found")
    if "configure" not in access.GRANTS[role]:
        raise HTTPException(403, f"Your role in this workspace is {access.NAMES[role]}, which does "
                                 "not allow adding projects")


@app.delete("/projects/{project_id}")
def remove_project(project_id: str, who: Auth):
    """Permanently delete the project, its runs, evidence, knowledge and saved sessions."""
    with store.session() as session:
        owned_project(session, who, project_id)
    try:
        runs = delete_project(store, settings, project_id)
    except LookupError as exc:
        raise HTTPException(404, "Project not found") from exc
    except ProjectBusy as exc:
        raise HTTPException(409, str(exc)) from exc
    store.audit(who.actor, "project.delete", project_id)
    return {"status": "deleted", "runs": runs}


@app.delete("/projects/{project_id}/knowledge")
def delete_knowledge(
    project_id: str, source: Annotated[str, Query(min_length=1, max_length=500)], who: Auth,
):
    with store.session() as session:
        owned_project(session, who, project_id)
    if not remove_source(store, project_id, source):
        raise HTTPException(404, "Knowledge source not found")
    store.audit(who.actor, "knowledge.delete", project_id)
    return {"status": "deleted"}


@app.get("/projects/{project_id}/knowledge", response_model=list[KnowledgeSource])
def list_knowledge(project_id: str, who: Auth):
    with store.session() as session:
        owned_project(session, who, project_id)
    return knowledge_sources(store, project_id)


@app.post("/projects/{project_id}/knowledge", status_code=201)
def add_knowledge(project_id: str, body: KnowledgeInput, who: Auth):
    with store.session() as session:
        owned_project(session, who, project_id)
    try:
        return {"chunks": ingest_knowledge(store, project_id, body.source, body.content)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/projects/{project_id}/sessions", response_model=list[SavedSession])
def saved_sessions(project_id: str, who: Auth):
    with store.session() as session:
        owned_project(session, who, project_id)
    return [SavedSession(credential_reference=reference, created_at=created_at)
            for reference, created_at in list_storage_states(settings, project_id)]


@app.post("/projects/{project_id}/sessions", status_code=201)
def add_session(project_id: str, body: SessionInput, who: Auth):
    with store.session() as session:
        project = owned_project(session, who, project_id)
        try:
            check_url(project.url, settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        project_url = project.url
    try:
        reference = save_storage_state(settings, project_id, project_url, body.storage_state)
    except ValueError as exc:
        status_code = 503 if "encryption" in str(exc).lower() else 422
        raise HTTPException(status_code, str(exc)) from exc
    store.audit(who.actor, "session.create", project_id)
    return {"credential_reference": reference, "project_id": project_id}


@app.delete("/projects/{project_id}/sessions/{reference}")
def remove_session(project_id: str, reference: str, who: Auth):
    with store.session() as session:
        owned_project(session, who, project_id)
    try:
        deleted = delete_storage_state(settings, project_id, reference)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not deleted:
        raise HTTPException(404, "Browser session not found")
    store.audit(who.actor, "session.delete", project_id)
    return {"status": "deleted"}


@app.get("/projects/{project_id}/knowledge/search", response_model=KnowledgeMatches)
def retrieve_knowledge(project_id: str, q: str, who: Auth):
    with store.session() as session:
        owned_project(session, who, project_id)
    # Requirements, screens and findings change without anybody asking for a new index.
    with suppress(ApiException, OSError):
        sync_knowledge(store, project_id)
    found = retrieve(store, project_id, q)
    return {"results": found.matches, "reduced": found.reduced}


def form_testing_blocked() -> str | None:
    return settings.ai_blocked()


@app.get("/capabilities", response_model=Capabilities)
def capabilities(_: Auth):
    reason = form_testing_blocked()
    return Capabilities(
        web_url=settings.web_origin,
        form_testing=reason is None, form_testing_reason=reason, model=settings.ai.model,
        provider=settings.ai.provider,
        max_run_cost_usd=float(settings.max_authorized_run_cost_usd),
        allowed_origins=sorted(settings.origins),
        saved_sessions=bool(settings.session_state_encryption_key),
        github_repositories=sorted(
            name for item in settings.github_repositories.split(",") if (name := item.strip())
        ) if settings.github_token else [],
        artifact_retention_days=settings.artifact_retention_days,
        max_active_runs_per_user=settings.max_active_runs_per_user,
    )


@app.get("/status", response_model=SystemStatus)
def system_status(_: Auth):
    """Asks the workers directly, so it takes about two seconds."""
    checks = probe()
    answers: dict[str, dict] = {}
    if checks["queue"]:
        with suppress(Exception):
            # A worker starts its browser once for this, which takes a moment.
            replies = queue.control.broadcast("browser_status", reply=True, timeout=2) or []
            answers = {name: answer for reply in replies for name, answer in reply.items()}
    return SystemStatus(
        database=checks["database"], queue=checks["queue"],
        document_search=checks["vector_store"], workers=len(answers),
        browser=next((item["browser"] for item in answers.values() if item.get("browser")), None))


@app.post("/projects", response_model=ProjectView, status_code=201)
def create_project(body: ProjectInput, who: Auth):
    try:
        check_url(body.url, settings)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with store.session.begin() as session:
        check_target(session, who, body.workspace_id)
        project = Project(**body.model_dump(), owner_id=who.id)
        session.add(project)
        session.flush()
        result = project_view(session, who, project)
        access.audited.set((project.id, project.workspace_id))
    store.audit(who.actor, "project.create", result.id)
    return result


def view(run: Run) -> RunView:
    return RunView(
        id=run.id,
        project_id=run.project_id,
        status=run.status,
        objective=run.request["objective"],
        report=run.report,
    )


def evaluation_history(project_id: str, who: Principal) -> History:
    with store.session() as session:
        project = owned_project(session, who, project_id)
        if not may(session, who, project, "approve"):
            raise HTTPException(403, "QA access required")
    return History(settings.redis_url, project_id)


@app.get("/projects/{project_id}/v1/evaluations")
def evaluations(project_id: str, who: Auth) -> list[Job]:
    return evaluation_history(project_id, who).list()


@app.get("/projects/{project_id}/v1/evaluations/{job_id}")
def evaluation_status(project_id: str, job_id: str, who: Auth) -> Job:
    for job in evaluation_history(project_id, who).list():
        if job.id == job_id:
            return job
    raise HTTPException(404, "Evaluation not found")


@app.get("/projects/{project_id}/v1/evaluations/{job_id}/export/{kind}")
def export_evaluation(project_id: str, job_id: str, who: Auth,
                      kind: Literal["json","markdown","junit","csv"]) -> Response:
    from bugpilot_evals.exports import render

    job = evaluation_status(project_id, job_id, who)
    if not job.report:
        raise HTTPException(409, "No completed report")
    mime, suffix = {"json":("application/json","json"), "csv":("text/csv","csv"),
                    "markdown":("text/markdown","md"), "junit":("application/xml","xml")}[kind]
    return Response(render(job.report, kind), media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="evaluation-{job.id}.{suffix}"'})


@app.post("/projects/{project_id}/v1/evaluations", status_code=202)
def start_evaluation(project_id: str, who: Auth,
                     dataset: Literal["development", "validation", "adversarial", "holdout", "all"]) -> Job:
    history = evaluation_history(project_id, who)
    job = history.create(dataset)
    if not job:
        raise HTTPException(409, "An evaluation is already active")
    try:
        queue.send_task("bugpilot.evaluate", args=[project_id, job.id], queue="evaluations")
    except Exception as exc:
        history.transition(job.id, {"queued"}, "error")
        raise HTTPException(503, "Evaluation queue unavailable") from exc
    return job


@app.post("/projects/{project_id}/v1/evaluations/{job_id}/cancel")
def cancel_evaluation(project_id: str, job_id: str, who: Auth) -> Job:
    job = evaluation_history(project_id, who).transition(job_id, {"queued", "running"}, "cancelled")
    if not job:
        raise HTTPException(409, "No active evaluation with that ID")
    return job


@app.get("/runs", response_model=list[RunView])
def runs(who: Auth):
    query = visible_projects(
        select(Run).join(Project).order_by(Run.created_at.desc()).limit(50), who)
    with store.session() as session:
        return [view(run) for run in session.scalars(query)]


def summary(run: Run, project: Project) -> RunSummary:
    request, report = run.request, run.report
    return RunSummary(
        id=run.id, project_id=project.id, project_name=project.name, project_url=project.url,
        status=cast(Any, run.status), objective=request["objective"], created_at=run.created_at,
        kind=request.get("kind") or "scan",
        tests=report.get("tests"), environment=report.get("environment"),
        submits_forms=request.get("authorize_synthetic_submissions",
                                  request.get("allow_writes", False)),
        budget=Budget.model_validate(request.get("budget", {})),
        audits=request.get("audits", []),
        provider=report.get("provider"), error=report.get("error"), stop=report.get("stop"),
        elapsed_seconds=report.get("elapsed_seconds"), tools=report.get("tools"),
        model_calls=report.get("model_calls"),
        estimated_cost_usd=report.get("estimated_cost_usd"),
        datasets=len(report.get("datasets", [])),
        scenarios=dict(Counter(
            item.get("status", "unknown") for item in report.get("scenario_results", [])
        )),
        findings=[
            FindingSummary(**{key: item.get(key, "") for key in FindingSummary.model_fields})
            for item in report.get("findings", [])
        ],
    )


# Declared before /runs/{run_id}, which would otherwise capture the path.
@app.get("/runs/summaries", response_model=list[RunSummary])
def run_summaries(
    who: Auth, project_id: str | None = None, status: RunStatus | None = None,
    before: datetime | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Newest first, without the full reports. Continue with the last `created_at` as `before`."""
    query = visible_projects(
        select(Run, Project).join(Project).order_by(Run.created_at.desc()).limit(limit), who)
    if project_id:
        query = query.where(Run.project_id == project_id)
    if status:
        query = query.where(Run.status == status)
    if before:
        query = query.where(Run.created_at < before)
    with store.session() as session:
        return [summary(run, project) for run, project in session.execute(query)]


@app.post("/runs", response_model=RunView, status_code=201)
def create_run(body: RunRequest, who: Auth):
    uses_model = body.authorize_synthetic_submissions and not body.whole_site
    if uses_model:
        if reason := form_testing_blocked():
            raise HTTPException(503, reason)
        # Through str: the float 0.1 is slightly larger than Decimal("0.10").
        if Decimal(str(body.budget.max_cost_usd)) > settings.max_authorized_run_cost_usd:
            raise HTTPException(422, "Run cost limit exceeds the operator-authorized maximum")
    with store.session.begin() as session:
        project = owned_project(session, who, body.project_id)
        check_environment(session, who, project)
        check_active_runs(session, who, project)
        if uses_model:
            try:
                access.check_spending(session, project, body.budget.max_cost_usd)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        try:
            check_url(project.url, settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if body.credential_reference:
            try:
                load_storage_state(
                    settings, project.id, body.credential_reference, project.url
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        run = Run(project_id=body.project_id, request=body.model_dump())
        run.max_runtime_seconds = body.budget.max_seconds
        session.add(run)
        session.flush()
        session.add(Dispatch(run_id=run.id, generation=0))
        result = view(run)
    store.audit(who.actor, "run.create", result.id)
    publish_pending(store, queue)
    return result


@app.get("/runs/{run_id}", response_model=RunView)
def get_run(run_id: str, who: Auth):
    return load_run(who, run_id)


@app.get("/runs/{run_id}/summary", response_model=RunSummary)
def run_summary(run_id: str, who: Auth):
    with store.session() as session:
        run = owned_run(session, who, run_id)
        project = session.get(Project, run.project_id)
        assert project
        return summary(run, project)


def load_run(who: Principal, run_id: str) -> RunView:
    with store.session() as session:
        return view(owned_run(session, who, run_id))


def run_section(who: Principal, run_id: str, section: str, event_kind: str | None = None):
    run = load_run(who, run_id)
    value = run.report.get(section)
    if value is not None:
        return value
    if event_kind:
        with store.session() as session:
            event = session.scalar(
                select(Event).where(Event.run_id == run_id, Event.kind == event_kind)
                .order_by(Event.id.desc()).limit(1)
            )
        if event:
            return event.payload.get(section, [])
    return []


@app.get("/runs/{run_id}/forms", responses={200: {"model": list[FormInfo]}})
def run_forms(run_id: str, who: Auth):
    return run_section(who, run_id, "forms", "discovery")


@app.get("/runs/{run_id}/datasets", responses={200: {"model": list[Dataset]}})
def run_datasets(run_id: str, who: Auth):
    return run_section(who, run_id, "datasets", "datasets")


@app.get("/runs/{run_id}/findings", responses={200: {"model": list[ReviewedFinding]}})
def run_findings(run_id: str, who: Auth):
    result = load_run(who, run_id)
    if "findings" in result.report:
        return result.report["findings"]
    with store.session() as session:
        rows = session.scalars(
            select(Event).where(Event.run_id == run_id, Event.kind == "finding")
            .order_by(Event.id)
        )
        return [event.payload for event in rows]


@app.patch("/runs/{run_id}/findings/{finding_id}", responses={200: {"model": ReviewedFinding}})
def review_finding(run_id: str, finding_id: str, body: FindingReview, who: Auth):
    """Adjust severity after human review. Evidence and verification stay untouched."""
    with store.session.begin() as session:
        run = owned_run(session, who, run_id)
        session.refresh(run, with_for_update=True)
        if run.status in STREAMING:
            raise HTTPException(409, "Review findings after the run has ended")
        findings = [dict(item) for item in run.report.get("findings", [])]
        finding = next((item for item in findings if item["id"] == finding_id), None)
        if finding is None:
            raise HTTPException(404, "Finding not found")
        review = {"previous_severity": finding["severity"], "severity": body.severity,
                  "note": body.note, "reviewed_by": who.name}
        finding.update(severity=body.severity, review=review)
        record = session.scalar(select(FindingRecord).where(
            FindingRecord.project_id == run.project_id, FindingRecord.fingerprint == finding_id))
        if record and record.severity != body.severity:
            record.severity = body.severity
            note_finding(session, record, record.status, who.name,
                         f"Severity changed to {body.severity}. {body.note}".strip(), run_id)
        run.report = {**run.report, "findings": findings}
        session.add(Event(run_id=run.id, kind="finding_reviewed",
                          payload={"finding_id": finding_id, **review}))
    store.audit(who.actor, "finding.review", f"{run_id}/{finding_id}")
    return finding


@app.get("/runs/{run_id}/app-map", responses={200: {"model": AppMap}})
def run_app_map(run_id: str, who: Auth):
    return run_section(who, run_id, "app_map", "discovery") or {}


@app.get("/runs/{run_id}/audit", responses={200: {"model": AuditReport}})
def run_audit(run_id: str, who: Auth):
    return load_run(who, run_id).report.get("audit") or {}


@app.get("/runs/{run_id}/scenarios", responses={200: {"model": list[ScenarioResult]}})
def run_scenarios(run_id: str, who: Auth):
    run = load_run(who, run_id)
    if "scenario_results" in run.report:
        return run.report["scenario_results"]
    with store.session() as session:
        rows = session.scalars(
            select(Event).where(Event.run_id == run_id, Event.kind == "scenario_result")
            .order_by(Event.id)
        )
        return [event.payload for event in rows]


@app.get("/runs/{run_id}/coverage", responses={200: {"model": CoverageReport}})
def run_coverage(run_id: str, who: Auth):
    run = load_run(who, run_id)
    if run.report.get("coverage") is not None:
        return run.report["coverage"]
    forms = run_section(who, run_id, "forms", "discovery")
    datasets = run_section(who, run_id, "datasets", "datasets")
    scenarios = run_scenarios(run_id, who)
    attempted = {item.get("dataset_id") for item in scenarios
                 if item.get("status") != "stale" and item.get("dataset_id")}
    forms_covered = {item.get("form_index") for item in scenarios
                     if item.get("status") != "stale" and item.get("form_index") is not None}
    pages_covered = {item.get("page_url") for item in scenarios
                     if item.get("status") != "stale" and item.get("page_url")}
    total = max(len(datasets), len(attempted))
    return {
        "pages_discovered": len({form.get("page_url") for form in forms if form.get("page_url")}),
        "pages_with_executed_scenarios": len(pages_covered),
        "forms_discovered": len({form.get("index") for form in forms}),
        "forms_with_executed_scenarios": len(forms_covered),
        "datasets_generated": total,
        "datasets_attempted": len(attempted),
        "dataset_execution_percent": round(100 * len(attempted) / total, 1) if total else 0.0,
        "scope": "Covers the pages BugPilot found and the tests it generated, not the whole app",
    }


@app.post("/runs/{run_id}/cancel")
def cancel(run_id: str, who: Auth):
    return change_run(who, run_id, "cancel")


def change_run(who: Principal, run_id: str, action: str):
    with store.session() as session:
        owned_run(session, who, run_id)
    try:
        return {"status": transition(store, run_id, action)}
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/runs/{run_id}/pause")
def pause(run_id: str, who: Auth):
    return change_run(who, run_id, "pause")


@app.post("/runs/{run_id}/resume")
def resume(run_id: str, who: Auth):
    result = change_run(who, run_id, "resume")
    publish_pending(store, queue)
    return result


@app.post("/runs/{run_id}/findings/{finding_id}/issue-proposals")
def create_issue_proposal(run_id: str, finding_id: str, body: ProposalInput, who: Auth):
    with store.session() as session:
        owned_run(session, who, run_id)
    try:
        item = proposal(store, settings, run_id, finding_id, body.repository)
    except KeyError as exc:
        raise HTTPException(404, "Run not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.audit(who.actor, "approval.propose", item.id)
    return {"id": item.id, "status": item.status, "payload": item.payload,
            "digest": item.digest, "expires_at": item.expires_at.isoformat()}


@app.get("/approvals", response_model=list[ApprovalView])
def approvals(who: Auth):
    query = select(Approval).order_by(Approval.expires_at.desc()).limit(100)
    if not who.operator:
        query = visible_projects(query.join(Run, Approval.run_id == Run.id).join(Project), who)
    with store.session() as session:
        return [{"id": item.id, "run_id": item.run_id, "finding_id": item.finding_id,
                 "repository": item.repository, "payload": item.payload, "digest": item.digest,
                 "status": item.status, "expires_at": item.expires_at.isoformat(),
                 "result": item.result}
                for item in session.scalars(query)]


@app.post("/approvals/{approval_id}/decision")
def decide_approval(approval_id: str, body: DecisionInput, who: Operator):
    try:
        item = decide(store, approval_id, body.digest, body.approve)
    except KeyError as exc:
        raise HTTPException(404, "Approval not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    store.event(item.run_id, "approval_decided", {"approval_id": item.id, "status": item.status})
    store.audit(who.actor, f"approval.{item.status}", item.id)
    return {"id": item.id, "status": item.status}


@app.post("/approvals/{approval_id}/execute")
async def execute_approval(approval_id: str, who: Operator):
    store.audit(who.actor, "approval.execute", approval_id)
    try:
        return await execute_issue(store, settings, approval_id)
    except KeyError as exc:
        raise HTTPException(404, "Approval not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/approvals/{approval_id}/reconcile")
async def reconcile_approval(approval_id: str, who: Operator):
    store.audit(who.actor, "approval.reconcile", approval_id)
    try:
        return await execute_issue(store, settings, approval_id, reconcile=True)
    except KeyError as exc:
        raise HTTPException(404, "Approval not found") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/runs/{run_id}/events")
async def events(run_id: str, who: Auth, last_event_id: Annotated[int, Header()] = 0):
    load_run(who, run_id)

    async def stream():
        cursor = last_event_id
        while True:
            batch = await asyncio.to_thread(store.events, run_id, cursor)
            for event in batch:
                cursor = event["id"]
                yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
            item = await asyncio.to_thread(load_run, who, run_id)
            if not batch and item.status not in STREAMING:
                break
            yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/runs/{run_id}/live")
async def live(run_id: str, who: Auth):
    """Pictures of the running browser and the movements of its pointer, as server-sent events.

    Nothing of it is kept."""
    load_run(who, run_id)
    path = settings.artifact_dir / run_id / LIVE_NAME

    def read(known: tuple[int, str]) -> tuple[tuple[int, str], str | None]:
        try:
            hands = path.with_name(HANDS_NAME).read_text(encoding="utf-8")
        except OSError:
            hands = "[]"
        try:
            seen = path.stat().st_mtime_ns, hands
            return seen, base64.b64encode(path.read_bytes()).decode() if seen != known else None
        except OSError:
            return (0, "[]"), None

    async def stream():
        known, checks = (-1, ""), 0
        while True:
            if checks % 10 == 0:
                # Access can be withdrawn, and the run can end.
                item = await asyncio.to_thread(load_run, who, run_id)
                if item.status not in WATCHABLE:
                    break
                with suppress(OSError):  # The run may not have a folder yet.
                    path.with_name(WATCHED_NAME).touch()
                yield ": heartbeat\n\n"
            checks += 1
            seen, image = await asyncio.to_thread(read, known)
            if seen != known:
                known = seen
                yield f"data: {json.dumps({'image': image, 'hands': json.loads(seen[1])})}\n\n"
            await asyncio.sleep(LIVE_PAUSE)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.get("/runs/{run_id}/report", responses={200: {"model": RunReport}})
def report(run_id: str, who: Auth):
    return load_run(who, run_id).report


@app.get("/runs/{run_id}/artifacts/{name}")
def artifact(run_id: str, name: str, who: Auth):
    load_run(who, run_id)
    root = settings.artifact_dir.resolve()
    directory = (root / run_id).resolve()
    path = (directory / name).resolve()
    if not directory.is_relative_to(root) or path.parent != directory:
        raise HTTPException(404)
    if path.suffix not in {".png", ".py", ".zip", ".webm", ".json"} or not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, filename=name, headers={"X-Content-Type-Options": "nosniff"})


@app.get("/me", response_model=MeView)
def me(who: Auth):
    return {"id": who.id, "name": who.name, "operator": who.operator}


@app.post("/sign-in", response_model=MeView)
def sign_in(who: Auth):
    """Check an access token and record that it was used to sign in."""
    store.audit(who.actor, "user.sign_in", who.actor)
    return {"id": who.id, "name": who.name, "operator": who.operator}


@app.get("/metrics/summary", response_model=MetricsSummary)
def metrics_summary(who: Auth):
    return summarize(store, who.id)


@app.get("/users", response_model=list[UserView])
def users(_: Operator):
    with store.session() as session:
        return [{"id": user.id, "name": user.name, "active": user.active,
                 "token_expires_at": user.token_expires_at,
                 "created_at": user.created_at.isoformat()}
                for user in session.scalars(select(User).order_by(User.created_at))]


def new_token(body: TokenInput) -> tuple[str, datetime]:
    expires_at = datetime.now(UTC) + timedelta(days=body.expires_in_days)
    return "bp_" + secrets.token_urlsafe(32), expires_at


@app.post("/users", status_code=201)
def create_user(body: UserInput, who: Operator):
    """Return the new token once. Only its hash is stored, so it cannot be shown again."""
    token, expires_at = new_token(body)
    try:
        with store.session.begin() as session:
            user = User(name=body.name, token_hash=token_hash(token), token_expires_at=expires_at)
            session.add(user)
            session.flush()
            user_id = user.id
    except IntegrityError as exc:
        raise HTTPException(409, "A user with this name already exists") from exc
    store.audit(who.actor, "user.create", user_id)
    return {"id": user_id, "name": body.name, "token": token, "token_expires_at": expires_at}


@app.post("/users/{user_id}/token")
def replace_token(user_id: str, body: TokenInput, who: Operator):
    """Issue a new token. The previous one stops working immediately."""
    token, expires_at = new_token(body)
    with store.session.begin() as session:
        user = session.get(User, user_id)
        if user is None or not user.active:
            raise HTTPException(404, "Active user not found")
        user.token_hash, user.token_expires_at = token_hash(token), expires_at
    store.audit(who.actor, "user.replace_token", user_id)
    return {"id": user_id, "token": token, "token_expires_at": expires_at}


@app.delete("/users/{user_id}")
def deactivate_user(user_id: str, who: Operator):
    """Revoke access immediately. Projects and run history are kept."""
    with store.session.begin() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(404, "User not found")
        user.active = False
    store.audit(who.actor, "user.deactivate", user_id)
    return {"status": "deactivated"}


# Last, because these routes use the definitions above.
from bugpilot_api.automation import router as automation_router  # noqa: E402
from bugpilot_api.fixing import router as fixing_router  # noqa: E402
from bugpilot_api.navigation_routes import router as navigation_router  # noqa: E402
from bugpilot_api.product_routes import router as product_router  # noqa: E402
from bugpilot_api.testing import router as testing_router  # noqa: E402
from bugpilot_api.understanding import router as understanding_router  # noqa: E402
from bugpilot_api.workflow_routes import router as workflow_router  # noqa: E402
from bugpilot_api.workspaces import router as workspaces_router  # noqa: E402

app.include_router(testing_router)
app.include_router(automation_router)
app.include_router(understanding_router)
app.include_router(workspaces_router)
app.include_router(workflow_router)
app.include_router(fixing_router)
app.include_router(navigation_router)
app.include_router(product_router)
