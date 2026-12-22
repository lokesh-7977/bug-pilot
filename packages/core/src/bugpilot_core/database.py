from collections import Counter
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    select,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, validates


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    """A person who can sign in. The operator is the row whose id is accounts.OPERATOR."""
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # Lower case. Empty only for people who were added before accounts had an email address.
    email: Mapped[str | None] = mapped_column(String(254), unique=True, nullable=True)
    # Empty until the person opened the link to set one.
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class Credential(Base):
    """What lets a person in besides the password: a sign-in, a tool's token, a one-time link."""
    __tablename__ = "credentials"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    # The tool that uses it, in the person's own words.
    name: Mapped[str] = mapped_column(String(100), default="")
    # SHA-256 of 256 random bits. The value itself is shown once and never stored.
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # Null only for tokens that were made before every token had to end.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Connection(Base):
    """A service that BugPilot uses with a key of the operator: the AI model, GitHub, Qdrant."""
    __tablename__ = "connections"
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    # Encrypted with SESSION_STATE_ENCRYPTION_KEY, which is not in the database.
    secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The last characters, so that people recognise the key.
    hint: Mapped[str] = mapped_column(String(8), default="")
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(60))
    resource: Mapped[str] = mapped_column(String(200))
    # Not foreign keys: entries outlive what they describe.
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    workspace_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True
    )


class Workspace(Base):
    """Projects that several people share."""
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    max_active_runs: Mapped[int] = mapped_column(Integer, default=3)
    # Null means that only the limit of each run applies.
    monthly_ai_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Membership(Base):
    __tablename__ = "memberships"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Invitation(Base):
    """Lets one person join. The code itself is shown once and never stored."""
    __tablename__ = "invitations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(String(200), default="")
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class AiUsage(Base):
    """What AI requests outside of runs cost. Runs keep their cost in their report."""
    __tablename__ = "ai_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(36))
    workspace_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    cost_usd: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(String(2048))
    # Null means the project belongs to the operator.
    owner_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    # Set for a shared project. Then roles decide, and the owner above is only who added it.
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id"), nullable=True, index=True
    )
    # Changes that people made to the application map: key -> {feature, hidden}.
    map_edits: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # What the stored product knowledge was derived from. It is derived again when this changes.
    product_state: Mapped[str] = mapped_column(String(40), default="", server_default="")


IN_LISTS = ("tests", "environment", "provider", "error", "stop", "elapsed_seconds", "tools",
            "model_calls", "estimated_cost_usd")
FINDING_IN_LISTS = ("id", "title", "severity", "status", "confidence", "category", "page_url")


def short(report: dict) -> dict:
    """What lists show about a run."""
    return {
        **{key: report[key] for key in IN_LISTS if key in report},
        "datasets": len(report.get("datasets") or []),
        "scenarios": dict(Counter(item.get("status", "unknown")
                                  for item in report.get("scenario_results") or [])),
        "findings": [{key: item.get(key, "") for key in FINDING_IN_LISTS}
                     for item in report.get("findings") or []]}


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued")
    request: Mapped[dict] = mapped_column(JSON)
    # May have several megabytes, so it is read only when somebody uses it.
    report: Mapped[dict] = mapped_column(JSON, default=dict, deferred=True)
    # Follows the report by itself.
    summary: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    generation: Mapped[int] = mapped_column(Integer, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resume_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    max_runtime_seconds: Mapped[int] = mapped_column(Integer, default=180)
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )

    @validates("report")
    def _follow(self, _name: str, report: dict) -> dict:
        self.summary = short(report)
        return report


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    # Set where the same event must not be stored twice.
    key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)


class Recording(Base):
    """A video of the browser, such as the repeat check of a defect."""
    __tablename__ = "recordings"
    __table_args__ = (UniqueConstraint("run_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    # Findings and executions name their recording with it.
    name: Mapped[str] = mapped_column(String(200))
    size: Mapped[int] = mapped_column(Integer)
    # Never loaded by accident, because it may have 25 MB.
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))


class WorkflowRecord(Base):
    """One form, search or set of checks. A run works on exactly one at a time."""
    __tablename__ = "workflows"
    __table_args__ = (
        UniqueConstraint("run_id", "key"),
        Index("uq_workflows_running", "run_id", unique=True,
              postgresql_where=text("status = 'running'"),
              sqlite_where=text("status = 'running'")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    key: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    page_url: Mapped[str] = mapped_column(String(2000), default="")
    status: Mapped[str] = mapped_column(String(30))
    # The complete report: coverage, counts, findings, limits and what was left behind.
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowCase(Base):
    """A row of the value table: what was entered, what should happen, and what happened."""
    __tablename__ = "workflow_cases"
    __table_args__ = (UniqueConstraint("workflow_id", "key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflows.id"))
    key: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    field: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(20))
    expected: Mapped[str] = mapped_column(Text, default="")
    actual: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict] = mapped_column(JSON)


class Dispatch(Base):
    __tablename__ = "dispatches"
    __table_args__ = (
        UniqueConstraint("run_id", "generation"),
        Index("ix_dispatches_status_available_at", "status", "available_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    last_error: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Store:
    def __init__(self, url: str):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.session = sessionmaker(self.engine, expire_on_commit=False)

    def event(self, run_id: str, kind: str, payload: dict):
        with self.session.begin() as session:
            session.add(Event(run_id=run_id, kind=kind, payload=payload))

    def audit(self, actor: str, action: str, resource: str) -> None:
        from bugpilot_core.access import audited

        project_id, workspace_id = audited.get()
        with self.session.begin() as session:
            session.add(AuditLog(actor=actor, action=action, resource=resource[:200],
                                 project_id=project_id, workspace_id=workspace_id))

    def events(self, run_id: str, after: int = 0) -> list[dict]:
        with self.session() as session:
            rows = session.scalars(
                select(Event)
                .where(Event.run_id == run_id, Event.id > after)
                .order_by(Event.id)
                .limit(100)
            )
            return [
                {
                    "id": e.id,
                    "kind": e.kind,
                    "payload": e.payload,
                    "created_at": e.created_at.isoformat(),
                }
                for e in rows
            ]


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (UniqueConstraint("run_id", "finding_id", "repository"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    finding_id: Mapped[str] = mapped_column(String(100))
    repository: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class KnowledgeChunk(Base):
    """Project-scoped source text for retrieval-augmented test planning."""
    __tablename__ = "knowledge_chunks"
    __table_args__ = (UniqueConstraint("project_id", "kind", "source", "ordinal",
                                       name="knowledge_chunks_place_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    source: Mapped[str] = mapped_column(String(500))
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(String(12000))
    # Of the text that was embedded, together with the model. The same hash needs no new vector.
    content_hash: Mapped[str] = mapped_column(String(64))
    # document, requirement, api, code, screen, finding or fact.
    kind: Mapped[str] = mapped_column(String(20), default="document", server_default="document")
    # The exact name, such as REQ-12, POST /api/orders or /orders/new.
    ref: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # The headings above the part.
    title: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # The end of the part before, when a section was cut here.
    before: Mapped[str] = mapped_column(String(200), default="", server_default="")
    version: Mapped[str] = mapped_column(String(100), default="", server_default="")
    line_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    line_end: Mapped[int | None] = mapped_column(Integer, nullable=True)


def now() -> datetime:
    return datetime.now(UTC)


class Environment(Base):
    """Where tests run. Secret values are encrypted and never returned by the API."""
    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(20))
    base_url: Mapped[str] = mapped_column(String(2048))
    api_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    variables: Mapped[dict] = mapped_column(JSON, default=dict)
    secrets: Mapped[str | None] = mapped_column(Text, nullable=True)
    secret_names: Mapped[list] = mapped_column(JSON, default=list)
    allow_writes: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only administrators and owners may start tests here.
    restricted: Mapped[bool] = mapped_column(Boolean, default=False)
    # Tests that run before and after each run: {"setup": [case ids], "cleanup": [case ids]}.
    hooks: Mapped[dict] = mapped_column(JSON, default=dict)
    inbox: Mapped[dict] = mapped_column(JSON, default=dict)
    # Kinds of users. They name secrets and never hold their values.
    logins: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ProductFact(Base):
    """One claim about the product, with its sources, its versions and what a person said about it."""
    __tablename__ = "product_facts"
    __table_args__ = (UniqueConstraint("project_id", "kind", "key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(300))
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))
    confidence: Mapped[float] = mapped_column(Float)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    # Numbers that change with each run and make no new version.
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    links: Mapped[list] = mapped_column(JSON, default=list)
    # derived or person.
    origin: Mapped[str] = mapped_column(String(20), default="derived")
    # Digest of what was derived last. Empty when nothing says it any more.
    basis: Mapped[str] = mapped_column(String(64), default="")
    correction: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    history: Mapped[list] = mapped_column(JSON, default=list)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class NavPlace(Base):
    """A state of the interface that a run saw: a page, or a page with a dialog on it."""
    __tablename__ = "nav_places"
    __table_args__ = (UniqueConstraint("project_id", "scope_key", "key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    # The environment and the role, because not everybody sees the same.
    scope_key: Mapped[str] = mapped_column(String(64))
    scope: Mapped[dict] = mapped_column(JSON)
    key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(JSON)
    first_run_id: Mapped[str] = mapped_column(String(36))
    last_run_id: Mapped[str] = mapped_column(String(36))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class NavMove(Base):
    """One action that leads, or may lead, from one place to another."""
    __tablename__ = "nav_moves"
    __table_args__ = (UniqueConstraint("project_id", "scope_key", "key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    # The environment and the role, because not everybody sees the same.
    scope_key: Mapped[str] = mapped_column(String(64))
    scope: Mapped[dict] = mapped_column(JSON)
    key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20))
    data: Mapped[dict] = mapped_column(JSON)
    first_run_id: Mapped[str] = mapped_column(String(36))
    last_run_id: Mapped[str] = mapped_column(String(36))
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FindingRecord(Base):
    """One defect of a project, across every run that observed it."""
    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("project_id", "fingerprint"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), index=True)
    # How the expectation was established: deterministic, heuristic or ai.
    basis: Mapped[str] = mapped_column(String(20), default="deterministic")
    first_run_id: Mapped[str] = mapped_column(String(36))
    last_run_id: Mapped[str] = mapped_column(String(36))
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    # The finding as the latest run reported it, including its evidence.
    data: Mapped[dict] = mapped_column(JSON)
    # How far the work on it is, apart from what BugPilot measured: open, in_progress or
    # fix_submitted.
    stage: Mapped[str] = mapped_column(String(20), default="open")
    # The name of the person who works on it.
    assignee: Mapped[str] = mapped_column(String(100), default="")
    # The run that checks the fix.
    verify_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class FindingEvent(Base):
    __tablename__ = "finding_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20))
    # status, work or comment.
    kind: Mapped[str] = mapped_column(String(10), default="status")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FixPrompt(Base):
    """One version of a prompt for fixing a set of findings. Versions are never changed."""
    __tablename__ = "fix_prompts"
    __table_args__ = (UniqueConstraint("group_key", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    # Stands for the set of findings.
    group_key: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(20))
    origin: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FixPromptFinding(Base):
    __tablename__ = "fix_prompt_findings"
    prompt_id: Mapped[str] = mapped_column(ForeignKey("fix_prompts.id"), primary_key=True)
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("findings.id"), primary_key=True, index=True)


class Case(Base):
    """A saved test. `spec` is a typed CaseSpec; every change adds a CaseVersion."""
    __tablename__ = "test_cases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(2000), default="")
    kind: Mapped[str] = mapped_column(String(20))
    feature: Mapped[str] = mapped_column(String(120), default="")
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    risk: Mapped[str] = mapped_column(String(20))
    tags: Mapped[list] = mapped_column(JSON, default=list)
    requirements: Mapped[list] = mapped_column(JSON, default=list)
    # Tests that run before and after each attempt of this one.
    hooks: Mapped[dict] = mapped_column(JSON, default=dict)
    spec: Mapped[dict] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1)
    # draft, approved, rejected or disabled. Only approved tests run as part of a suite.
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    status_reason: Mapped[str] = mapped_column(String(500), default="")
    origin: Mapped[str] = mapped_column(String(20), default="manual")
    # A group key that lets generated tests be replaced without touching manual ones.
    origin_ref: Mapped[str] = mapped_column(String(200), default="")
    finding_id: Mapped[str | None] = mapped_column(
        ForeignKey("findings.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CaseVersion(Base):
    __tablename__ = "test_case_versions"
    __table_args__ = (UniqueConstraint("case_id", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("test_cases.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(500), default="")
    actor: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Suite(Base):
    __tablename__ = "test_suites"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(20), default="regression")
    description: Mapped[str] = mapped_column(String(1000), default="")
    hooks: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SuiteCase(Base):
    __tablename__ = "test_suite_cases"
    suite_id: Mapped[str] = mapped_column(ForeignKey("test_suites.id"), primary_key=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("test_cases.id"), primary_key=True, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class RunInput(Base):
    """A one-time code that a run waits for. The encrypted value is erased when it is read."""
    __tablename__ = "run_inputs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    # waiting, given, used or expired.
    status: Mapped[str] = mapped_column(String(10), default="waiting")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Execution(Base):
    """The result of one saved test in one run."""
    __tablename__ = "test_executions"
    __table_args__ = (UniqueConstraint("run_id", "case_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    case_id: Mapped[str] = mapped_column(ForeignKey("test_cases.id"), index=True)
    case_version: Mapped[int] = mapped_column(Integer)
    # passed, failed, blocked, inconclusive or skipped.
    status: Mapped[str] = mapped_column(String(20))
    flaky: Mapped[bool] = mapped_column(Boolean, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class HealingEvent(Base):
    """A located replacement for an element that moved. Applied only after approval."""
    __tablename__ = "healing_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("test_cases.id"), index=True)
    case_version: Mapped[int] = mapped_column(Integer)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    step: Mapped[int] = mapped_column(Integer)
    before: Mapped[dict] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(500))
    score: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ApiContract(Base):
    __tablename__ = "api_contracts"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    document: Mapped[dict] = mapped_column(JSON)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    cron: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    # tests: saved tests. pages: page checks, without forms and without an AI model.
    kind: Mapped[str] = mapped_column(String(20), default="tests")
    suite_id: Mapped[str | None] = mapped_column(ForeignKey("test_suites.id"), nullable=True)
    environment_id: Mapped[str | None] = mapped_column(
        ForeignKey("environments.id"), nullable=True)
    allow_writes: Mapped[bool] = mapped_column(Boolean, default=False)
    concurrency: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Why the last time did not start a run. Empty when it did.
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Channel(Base):
    __tablename__ = "notification_channels"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))
    # Address and signing secret, encrypted. Only the host is ever shown.
    target: Mapped[str] = mapped_column(Text)
    host: Mapped[str] = mapped_column(String(255))
    signed: Mapped[bool] = mapped_column(Boolean, default=False)
    when: Mapped[str] = mapped_column(String(20), default="problems")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Delivery(Base):
    __tablename__ = "notification_deliveries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    channel_id: Mapped[str] = mapped_column(ForeignKey("notification_channels.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, index=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Requirement(Base):
    """A rule about the product. Only accepted ones count in coverage and are given to a model."""
    __tablename__ = "requirements"
    __table_args__ = (UniqueConstraint("project_id", "number"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    feature: Mapped[str] = mapped_column(String(120), default="")
    # The document it was read from. Empty when a person typed it.
    source: Mapped[str] = mapped_column(String(500), default="")
    line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # proposed, accepted, rejected or outdated (no longer in its document).
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    version: Mapped[int] = mapped_column(Integer, default=1)
    history: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    @property
    def key(self) -> str:
        """How tests refer to it."""
        return f"REQ-{self.number}"


class SourceSnapshot(Base):
    """What an analysis found in source code. The code itself is not kept."""
    __tablename__ = "source_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    revision: Mapped[str] = mapped_column(String(100), default="")
    analysis: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
