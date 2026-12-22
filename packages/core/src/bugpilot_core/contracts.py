from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Budget(StrictModel):
    # Covers discovery, scenarios, audits and every independent verification replay.
    max_tools: int = Field(default=120, ge=1, le=10_000)
    max_scenarios: int = Field(default=8, ge=1, le=200)
    max_pages: int = Field(default=8, ge=1, le=100)
    max_retries_per_action: int = Field(default=1, ge=0, le=3)
    max_consecutive_failures: int = Field(default=2, ge=1, le=10)
    max_candidate_findings: int = Field(default=15, ge=1, le=200)
    max_repeated_state_actions: int = Field(default=3, ge=1, le=10)
    max_no_progress: int = Field(default=3, ge=1, le=10)
    max_verification_attempts: int = Field(default=1, ge=1, le=5)
    max_seconds: int = Field(default=180, ge=10, le=3600)
    max_model_calls: int = Field(default=10, ge=1, le=30)
    max_tokens: int = Field(default=30000, ge=1000, le=100000)
    max_cost_usd: float = Field(default=0.10, gt=0, le=10)


AuditCheck = Literal[
    "runtime", "links", "accessibility", "responsive", "controls", "performance", "inputs",
]
# "inputs" fills in fields, so it only runs with permission, as a part of `whole_site`.
ALL_AUDITS: list[AuditCheck] = [
    "runtime", "links", "accessibility", "responsive", "controls", "performance",
]


class RunRequest(StrictModel):
    project_id: str
    objective: str = Field(min_length=5, max_length=2000)
    # Opaque reference to operator-managed browser state; never a username/password.
    credential_reference: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{32}$",
        description="Opaque reference to an encrypted, project-scoped Playwright session",
    )
    # Somebody watches the run and can sign in when the site asks for it.
    ask_sign_in: bool = Field(default_factory=lambda: False)
    # Optional behavior the user specifically wants checked. The planner still explores
    # the rest of the observed interface within scope and budget.
    focus_behavior: str | None = Field(default=None, min_length=3, max_length=1000)
    authorize_synthetic_submissions: bool = False
    # Open every page, use every field and button, and test every form, in a fixed order and
    # without a model. Pages and forms that differ only in their record are sampled.
    whole_site: bool = Field(default_factory=lambda: False)
    # Flows are tested one after the other, each to its end. When one cannot be finished, the run
    # stops there. With this it goes on with the next one.
    continue_after_unfinished: bool = Field(default_factory=lambda: False)
    # Deterministic, model-free page checks. They only use budget left after scenarios.
    audits: list[AuditCheck] = Field(default_factory=lambda: list(ALL_AUDITS), max_length=6)
    # Open tabs, menus, dialogs and disclosures during discovery. Non-GET requests are blocked
    # while exploring, so this never needs submission permission.
    # The factories below keep these optional for generated TypeScript clients, which treat a
    # property with a schema default as required.
    explore_controls: bool = Field(default_factory=lambda: True)
    # Playwright trace of each verification replay; never recorded for authenticated runs.
    capture_trace: bool = Field(default_factory=lambda: False)
    # Pages that are never opened, with everything below them. A star stands for anything.
    exclude_paths: list[Annotated[str, Field(pattern=r"^/\S{1,199}$")]] = Field(
        default_factory=list, max_length=50)
    # Browsers that check pages at the same time.
    concurrency: int = Field(default_factory=lambda: 1, ge=1, le=4)
    budget: Budget = Field(default_factory=Budget)
    seed: int = Field(default=42, ge=0, le=2147483647)

    @model_validator(mode="after")
    def whole_site_needs_permission(self):
        if self.whole_site and not self.authorize_synthetic_submissions:
            raise ValueError("Testing the whole site fills in forms, so it needs permission")
        return self


class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(max_length=2048)
    # Null makes it a personal project.
    workspace_id: str | None = None


class ControlRef(StrictModel):
    """Re-resolvable reference to a control that reveals interface, by role and name."""
    kind: Literal["tab", "menu", "dialog", "disclosure", "button"]
    role: str
    name: str
    nth: int = 0
    # In a row of a table, so what it opens is about that one record.
    row: bool = False


class FieldInfo(StrictModel):
    index: int
    control_indices: list[int] = Field(default_factory=list)
    label: str
    kind: str
    name: str = ""
    placeholder: str = ""
    autocomplete: str = ""
    required: bool = False
    constraint_source: str = "observed_html_constraints"
    min_length: int = -1
    max_length: int = -1
    min_value: str | None = None
    max_value: str | None = None
    step: str | None = None
    accept: str = ""
    multiple: bool = False
    options: list[str] = Field(default_factory=list)
    # What a list or a calendar shows before anybody uses it: a value or a hint.
    current: str = ""
    visible: bool = True
    # 0 when present on load; n when the page creates it after n successful Next presses.
    wizard_step: int = 0


class FormInfo(StrictModel):
    index: int
    page_url: str | None = None
    page_form_index: int | None = None
    fields: list[FieldInfo]
    submit_label: str
    text: str
    visible: bool = True
    # It already holds somebody's data, so submitting it would overwrite a record.
    prefilled: bool = False
    # Controls that must be opened, in order, before the form is usable.
    reveal: list[ControlRef] = Field(default_factory=list)


class Dataset(StrictModel):
    id: str
    form_index: int
    page_url: str | None = None
    title: str
    values: dict[str, str]
    invalid_field: int | None = None
    # handle: either answer is right, as long as nothing breaks.
    expected: Literal["accept", "reject", "handle"]
    source: str
    seed: int
    category: Literal[
        "positive", "negative", "boundary", "relationship", "security", "error"] = "positive"
    # The connection breaks while the form saves.
    fault: bool = False
    expectation_source: str = "observed_html_constraints"
    generator_version: str = "1.1"
    field_mappings: dict[str, str] = Field(default_factory=dict)
    field_confidence: dict[str, float] = Field(default_factory=dict)


class Decision(StrictModel):
    dataset_id: str | None = None
    summary: str = Field(max_length=400)
    plan: list[str] = Field(default_factory=list, max_length=12)


class Outcome(StrictModel):
    dataset_id: str
    accepted: bool
    rejected: bool
    text: str
    screenshot: str
    url: str
    page_title: str = ""
    status_messages: list[str] = Field(default_factory=list)
    alert_messages: list[str] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    network_failures: list[str] = Field(default_factory=list)
    http_errors: list[str] = Field(default_factory=list)
    page_errors: list[str] = Field(default_factory=list)
    state_id: str = ""
    submitted: bool = True
    # The interface itself refused the invalid value, e.g. maxlength truncation.
    input_prevented: bool = False
    skipped_fields: list[str] = Field(default_factory=list)
    opened_tabs: list[str] = Field(default_factory=list)
    # Short messages that appeared in a corner of the page, and what the form said about a field.
    messages: list[str] = Field(default_factory=list)
    field_errors: dict[str, str] = Field(default_factory=dict)
    # Saving requests that followed, as "POST 201 /api/clients".
    writes: list[str] = Field(default_factory=list)
    # Values changed because the form explained what it wants, and what was finally sent.
    corrections: list[dict] = Field(default_factory=list)
    used_values: dict[str, str] = Field(default_factory=dict)
    # Was the new record found after the page was opened again? None when that was not checked.
    persisted: bool | None = None
    note: str = ""
    duration_ms: int = 0


class AuditObservation(StrictModel):
    """One deterministic page measurement. Always produced by a real browser."""
    check: AuditCheck | Literal["search"]
    rule: str
    target: str
    page_url: str
    viewport: str
    detail: str
    impact: str | None = None
    help_url: str | None = None
    occurrences: int = 1
    screenshot: str = ""


class RegressionStep(StrictModel):
    """Restricted action representation; the only input accepted by the test compiler."""
    action: Literal[
        "open_control", "fill", "set_checked", "check", "select", "choose", "upload", "set_value",
        "toggle", "pick_date", "open_part", "advance", "submit",
    ]
    label: str = ""
    # Use the accessible label only when it uniquely resolved to this control during replay.
    by_label: bool = False
    control: ControlRef | None = None
    control_index: int = 0
    value: str = ""
    accept: str = ""
    multiple: bool = False
    # The end of the value is different each time, because many forms refuse a duplicate.
    unique: bool = False


class Finding(StrictModel):
    id: str
    title: str
    status: Literal["verified", "intermittent", "unverified", "needs_review"]
    severity: Literal["critical", "high", "medium", "low", "informational"] = "informational"
    confidence: Literal["low", "medium", "high"] = "medium"
    expected: str
    actual: str
    source: str
    expectation_source: str = "observed_html_constraints"
    page_url: str = ""
    category: str = "functional"
    reproduction_steps: list[str] = Field(default_factory=list)
    verification: dict[str, int | str | bool] = Field(default_factory=dict)
    dataset: Dataset | None = None
    evidence: list[Outcome | AuditObservation]
    affected_pages: list[str] = Field(default_factory=list)
    viewport: str | None = None
    regression_file: str | None = None
    regression_status: Literal[
        "not_generated", "generated", "failed_as_expected", "passed", "blocked"
    ] = "not_generated"
    # The replayed steps, so that the defect can become a saved test.
    regression_steps: list[RegressionStep] = Field(default_factory=list)
    regression_form_index: int = 0
    # A complete saved test for this defect, when it needs other steps than a form.
    regression_spec: dict | None = None
    trace_file: str | None = None
    # The recording of a repeat check that showed the defect again.
    video_file: str | None = None


class FindingReview(StrictModel):
    severity: Literal["critical", "high", "medium", "low", "informational"]
    note: str = Field(default="", max_length=500)


class RunView(StrictModel):
    id: str
    project_id: str
    status: str
    objective: str
    report: dict


class ProjectView(ProjectInput):
    id: str
    workspace_name: str | None = None
    # What the caller may do here.
    role: Literal["viewer", "developer", "qa", "administrator", "owner"] = "owner"
