"""Response shapes published in the OpenAPI contract.

Models used with `response_model` describe values this API computes. The TypedDicts describe JSON
stored by the worker: they are only documented, never enforced, so that reports written by an
earlier release stay readable.
"""
from datetime import datetime
from typing import Literal, TypedDict

from bugpilot_core.contracts import (
    AuditCheck,
    Budget,
    ControlRef,
    Dataset,
    FieldInfo,
    Finding,
    FormInfo,
    Outcome,
    StrictModel,
)
from pydantic import ConfigDict

Severity = Literal["critical", "high", "medium", "low", "informational"]
FindingStatus = Literal["verified", "intermittent", "unverified", "needs_review"]
ScenarioStatus = Literal[
    "passed", "failed", "inconclusive", "stale", "blocked", "uncertain"
]
RunStatus = Literal[
    "queued", "running", "pause_requested", "paused", "cancel_requested", "cancelled",
    "completed", "completed_read_only", "budget_exhausted", "flow_unfinished", "interrupted",
    "failed",
]


class MeView(StrictModel):
    # Null for the operator, who belongs to no workspace and may open all of them.
    id: str | None
    name: str
    email: str | None
    operator: bool


class SetupState(StrictModel):
    needed: bool


class SignedIn(StrictModel):
    """The dashboard's server keeps the token in an encrypted cookie. Page code never gets it."""
    token: str
    expires_at: datetime
    me: MeView


class ToolToken(StrictModel):
    id: str
    name: str
    created_at: datetime
    expires_at: datetime | None


class Capabilities(StrictModel):
    """What this installation can do. Contains no secret and no key material."""
    # Where people open the dashboard.
    web_url: str
    form_testing: bool
    form_testing_reason: str | None
    provider: Literal["gemini", "openai", "anthropic", "ollama"]
    model: str
    max_run_cost_usd: float
    allowed_origins: list[str]
    saved_sessions: bool
    github_repositories: list[str]
    artifact_retention_days: int
    max_active_runs_per_user: int


class SystemStatus(StrictModel):
    """Whether the parts that do the work are there."""
    database: bool
    queue: bool
    # Optional. Without it, runs do not use the project's documents.
    document_search: bool
    workers: int
    # Version of the browser that a worker could start.
    browser: str | None


class FindingSummary(StrictModel):
    id: str
    title: str
    severity: Severity
    status: FindingStatus
    confidence: str
    category: str
    page_url: str


class RunSummary(StrictModel):
    id: str
    project_id: str
    project_name: str
    project_url: str
    status: RunStatus
    objective: str
    created_at: datetime
    # A scan explores the site. A test run repeats saved tests.
    kind: Literal["scan", "tests", "journey"]
    tests: dict[str, int] | None
    environment: str | None
    submits_forms: bool
    budget: Budget
    audits: list[AuditCheck]
    provider: str | None
    error: str | None
    stop: str | None
    elapsed_seconds: float | None
    tools: int | None
    model_calls: int | None
    estimated_cost_usd: float | None
    datasets: int
    scenarios: dict[str, int]
    findings: list[FindingSummary]


class SavedSession(StrictModel):
    credential_reference: str
    created_at: datetime


class KnowledgeSource(StrictModel):
    source: str
    chunks: int


class KnowledgeMatch(StrictModel):
    id: str
    source: str
    ordinal: int
    content: str
    score: float
    kind: str
    # The exact name, such as REQ-12 or POST /api/orders.
    ref: str
    title: str
    version: str
    # Which ways of looking found it: exact, words, meaning.
    found_by: list[str]
    line_start: int | None
    line_end: int | None


class KnowledgeMatches(StrictModel):
    results: list[KnowledgeMatch]
    # Why the search by meaning was left out. Empty when it was not.
    reduced: str = ""


class UserView(StrictModel):
    id: str
    name: str
    email: str | None
    active: bool
    # False until the person opened the link to choose one.
    has_password: bool
    created_at: datetime


class ApprovalView(StrictModel):
    id: str
    run_id: str
    finding_id: str
    repository: str
    payload: dict
    digest: str
    status: str
    expires_at: datetime
    result: dict


class MetricsSummary(StrictModel):
    runs_total: int
    runs_by_status: dict[str, int]
    runs_measured: int
    verified_findings: int
    verified_findings_by_severity: dict[str, int]
    verification_success_rate: float | None
    browser_tool_calls: int
    failed_tool_events: int
    rejected_planner_actions: int
    repeated_actions_prevented: int
    runs_using_a_model: int
    average_model_calls: float | None
    average_tokens: float | None
    estimated_cost_per_model_run_usd: float | None
    estimated_cost_per_verified_finding_usd: float | None
    average_duration_seconds: float | None
    p50_duration_seconds: float | None
    p95_duration_seconds: float | None
    scope: str


class FindingReviewRecord(TypedDict):
    previous_severity: Severity
    severity: Severity
    note: str
    reviewed_by: str


class ReviewedFinding(Finding):
    """A stored finding plus the latest human severity review."""
    review: FindingReviewRecord | None


class ScenarioResult(TypedDict, total=False):
    dataset_id: str
    form_index: int
    page_url: str | None
    category: str
    expected: Literal["accept", "reject"]
    expectation_source: str
    status: ScenarioStatus
    state_id: str
    input_prevented: bool
    error: str
    failure_class: str


class MappedPage(TypedDict, total=False):
    url: str
    status: int | None
    title: str
    headings: list[str]
    links: int
    buttons: int
    forms: int
    tabs: int
    dialogs: int
    iframes: int


class MappedState(TypedDict, total=False):
    page_url: str
    control: ControlRef
    effect: str
    target: str | None
    tab_url: str | None
    # What broke when this was opened. Empty when nothing did.
    problem: str


class UnexploredControl(TypedDict):
    page_url: str
    role: str
    name: str
    reason: str


class UnreachablePage(TypedDict):
    url: str
    error: str


class FreeField(TypedDict):
    """A field outside every form, such as a filter, and what to open before it can be seen."""
    page_url: str
    reveal: list[ControlRef]
    field: FieldInfo


class AppMap(TypedDict, total=False):
    fields: list[FreeField]
    # Pages that were not opened because they differ from opened ones only in their record.
    similar_pages: int
    pages: list[MappedPage]
    states: list[MappedState]
    navigation: list[list[str]]
    unexplored: list[UnexploredControl]
    unreachable_pages: list[UnreachablePage]
    unvisited_pages: list[str]
    blocked_writes: list[str]


class SlowRequest(TypedDict):
    url: str
    ms: int
    type: str


class PageSpeed(TypedDict):
    """One measured load on the machine that ran the check. Visitors may see other numbers."""
    page_url: str
    largest_paint_ms: int | None
    largest_element: str
    layout_shift: float
    moved_element: str
    first_byte_ms: int
    loaded_ms: int
    requests: int
    bytes: int
    slowest: list[SlowRequest]


class AuditReport(TypedDict, total=False):
    status: str
    reason: str | None
    checks: list[AuditCheck]
    viewports: dict[str, list[int]]
    pages_audited: list[str]
    pages_skipped: list[str]
    # Page URL to the artifact name of its first captured screenshot.
    screenshots: dict[str, str]
    observations: int
    distinct_candidates: int
    links_checked: int
    # Fields outside forms, only when the whole site was tested.
    fields_found: int
    fields_used: int
    axe_version: str | None
    performance: list[PageSpeed]
    scope: str


class CoverageReport(TypedDict, total=False):
    pages_discovered: int
    pages_with_executed_scenarios: int
    pages_audited: int
    forms_discovered: int
    forms_never_visible: int
    forms_with_executed_scenarios: int
    interface_states_revealed: int
    controls_unexplored: int
    fields_found: int
    fields_used: int
    pages_not_opened: int
    similar_pages: int
    datasets_generated: int
    datasets_attempted: int
    dataset_execution_percent: float
    scenario_results_by_status: dict[str, int]
    scope: str


class ReliabilityReport(TypedDict, total=False):
    failures_by_class: dict[str, int]
    repeated_actions_prevented: int
    browser_relaunches: int
    recovery_attempts: int
    consecutive_no_progress: int


class FixtureResult(TypedDict):
    """A setup or cleanup test that ran around the tests."""
    case_id: str
    title: str
    stage: str
    status: str
    reason: str | None
    # Empty when it ran once for the whole run.
    for_case: str


class JourneyStep(TypedDict):
    action: str
    why: str
    problem: str


class RepeatedStep(TypedDict, total=False):
    name: str
    status: str
    message: str


class JourneyReport(TypedDict, total=False):
    goal: str
    # reached, reached_once, not_reached, stopped or cancelled.
    outcome: str
    reason: str
    steps: list[JourneyStep]
    checked_again: list[RepeatedStep]
    allowed_changes: bool
    screenshot: str
    video: str
    case_id: str


WorkflowKind = Literal["form", "search", "quality", "journey", "tests"]
WorkflowStatus = Literal[
    "waiting", "running", "completed", "completed_with_findings", "partial", "inconclusive",
    "blocked", "skipped", "cancelled", "execution_error"]
CaseStatus = Literal[
    "planned", "passed", "failed", "observation", "inconclusive", "blocked", "skipped", "cancelled"]


class CoverageRow(StrictModel):
    category: str
    name: str
    planned: int
    executed: int
    # Why nothing of this kind was planned. Empty when something was.
    reason: str


class WorkflowView(StrictModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    position: int
    kind: WorkflowKind
    name: str
    page_url: str
    objective: str
    status: WorkflowStatus
    reason: str
    depends_on: list[str]
    coverage: list[CoverageRow]
    counts: dict[str, int]
    findings: list[str]
    cleanup: str
    limits: list[str]
    regressions: dict[str, str] = {}
    duration_ms: int
    cost_usd: float


class CaseRow(StrictModel):
    """One test: what was entered, what should happen and where that comes from, what happened."""
    model_config = ConfigDict(extra="ignore")
    id: str
    workflow: str
    workflow_name: str
    page_url: str
    title: str
    field: str
    action: str
    value: str
    values: dict[str, str]
    category: str
    seed: int | None
    preconditions: str
    expected: str
    oracle: str
    actual: str
    status: CaseStatus
    duration_ms: int
    evidence: list[str]
    findings: list[str]
    cleanup: str


class RunReport(TypedDict, total=False):
    """Empty until the run pauses or ends."""
    status: RunStatus
    error: str | None
    stop: str
    provider: str
    plan: list[str]
    workflows: list[WorkflowView]
    pages: list[str]
    forms: list[FormInfo]
    datasets: list[Dataset]
    scenario_results: list[ScenarioResult]
    outcomes: list[Outcome]
    findings: list[ReviewedFinding]
    app_map: AppMap
    audit: AuditReport
    journey: JourneyReport
    fixtures: list[FixtureResult]
    model: str
    coverage: CoverageReport
    reliability: ReliabilityReport
    tools: int
    tool_breakdown: dict[str, int]
    model_calls: int
    tokens: int
    elapsed_seconds: float
    estimated_cost_usd: float
    cost_basis: str
    limitations: list[str]
