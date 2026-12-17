"""Typed specifications of saved tests, and the rules that decide what a test may do."""
import re
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError, field_validator, model_validator

from bugpilot_core.contracts import AuditCheck, Budget, RegressionStep, StrictModel

Risk = Literal["read_only", "low", "state_changing", "destructive"]
RISKS: list[Risk] = ["read_only", "low", "state_changing", "destructive"]
CaseStatus = Literal["draft", "approved", "rejected", "disabled"]
ExecutionStatus = Literal["passed", "failed", "blocked", "inconclusive", "skipped"]
EnvironmentKind = Literal["local", "development", "staging", "production"]
Priority = Literal["critical", "high", "medium", "low"]
SuiteCategory = Literal[
    "smoke", "functional", "regression", "api", "authentication", "accessibility", "visual",
    "end_to_end",
]
Scalar = str | int | float | bool | None
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Pressing one of these may delete, pay for or send something.
DESTRUCTIVE_NAME = re.compile(
    r"\b(delete|remove|destroy|pay|purchase|buy|checkout|place order|transfer|deactivate|revoke|"
    r"unsubscribe|close account)\b", re.I,
)


class Target(StrictModel):
    """How to find an element, most meaningful attribute first."""
    role: str = ""
    name: str = Field(default="", max_length=300)
    label: str = Field(default="", max_length=300)
    placeholder: str = Field(default="", max_length=300)
    test_id: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=300)
    css: str = Field(default="", max_length=500)
    nth: int = Field(default=0, ge=0, le=200)

    def describe(self) -> str:
        if self.role:
            return f"{self.role} “{self.name}”" if self.name else self.role
        for value in (self.label, self.placeholder, self.test_id, self.text, self.css):
            if value:
                return f"“{value}”"
        return "the page"

    @property
    def empty(self) -> bool:
        return not (self.role or self.label or self.placeholder or self.test_id or self.text
                    or self.css)


class Fingerprint(StrictModel):
    """What an element looked like when the test last passed. Used only to propose healing."""
    tag: str = ""
    role: str = ""
    name: str = ""
    label: str = ""
    placeholder: str = ""
    test_id: str = ""
    id: str = ""
    field_name: str = ""
    type: str = ""
    text: str = ""
    classes: list[str] = Field(default_factory=list, max_length=30)
    container: str = ""


class BrowserStep(StrictModel):
    action: Literal[
        "open", "click", "fill", "select", "check", "uncheck", "press", "wait",
        # choose: pick from a list that opens while typing. upload: a harmless made-up file.
        # code: a one-time code. open_link: the link in a message. mock: answer a request
        # without the server. forget_session: what a browser holds after a login expired.
        "choose", "upload", "code", "open_link", "mock", "forget_session",
        "expect_visible", "expect_hidden", "expect_text", "expect_value", "expect_url",
        "expect_title", "expect_count", "expect_no_errors", "expect_screenshot",
        # The last action made this text appear. Text that was there before proves nothing.
        "expect_new_text",
    ]
    target: Target = Field(default_factory=Target)
    # A path, a text to type, an option, a key, or the expected value.
    value: str = Field(default="", max_length=4000)
    fingerprint: Fingerprint | None = None

    @property
    def asserts(self) -> bool:
        return self.action.startswith("expect_")


class Mock(StrictModel):
    """A made-up answer. A test that uses one says nothing about the real server."""
    # Part of the address. A star stands for anything.
    url: str = Field(min_length=1, max_length=500)
    method: str = ""
    status: int = Field(default=200, ge=200, le=599)
    body: Any = None
    # The connection breaks instead.
    fail: bool = False
    delay_ms: int = Field(default=0, ge=0, le=20_000)

    def fits(self, method: str, url: str) -> bool:
        if self.method and self.method.upper() != method:
            return False
        return re.search(".*".join(map(re.escape, self.url.split("*"))), url) is not None

    @classmethod
    def read(cls, text: str) -> "Mock":
        try:
            return cls.model_validate_json(text)
        except ValidationError as exc:
            raise ValueError("The made-up answer is not valid. Example: "
                             '{"url": "/api/orders", "status": 500}') from exc


class BrowserSpec(StrictModel):
    kind: Literal["browser"] = "browser"
    # Name of a login of the environment. Empty uses what the run was started with.
    login: str = Field(default_factory=str, max_length=40)
    start: str = Field(default="/", max_length=2000)
    viewport: Literal["desktop", "tablet", "mobile"] = "desktop"
    steps: list[BrowserStep] = Field(min_length=1, max_length=100)

    @field_validator("steps")
    @classmethod
    def readable(cls, steps: list[BrowserStep]) -> list[BrowserStep]:
        for step in steps:
            if step.action == "mock":
                Mock.read(step.value)
        return steps


class Assertion(StrictModel):
    type: Literal["status", "header", "json", "schema", "body", "time"]
    # status: "200", "2xx" or "400,422". header: its name. json: a path such as items[0].id.
    path: str = Field(default="", max_length=500)
    op: Literal[
        "equals", "not_equals", "contains", "matches", "exists", "absent", "type", "above",
        "below", "length",
    ] = "equals"
    value: Any = None


class ApiRequest(StrictModel):
    name: str = Field(default="", max_length=200)
    method: Literal["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    path: str = Field(min_length=1, max_length=2000)
    query: dict[str, Scalar | list[Scalar]] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict, max_length=30)
    body: Any = None
    content_type: Literal["json", "form", "none"] = "json"
    # Send the environment's Authorization header.
    authenticated: bool = True
    # Name of a login of the environment, to act as another kind of user.
    login: str = Field(default_factory=str, max_length=40)
    # A read that uses POST, as GraphQL queries and searches do.
    read_only: bool = False
    assertions: list[Assertion] = Field(default_factory=list, max_length=30)
    # Variable name -> JSON path in the response, for use by later requests as {{name}}.
    extract: dict[str, str] = Field(default_factory=dict, max_length=20)

    @field_validator("path")
    @classmethod
    def relative(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("Use a path that starts with one slash. The environment adds the site")
        return value


class ApiSpec(StrictModel):
    kind: Literal["api"] = "api"
    requests: list[ApiRequest] = Field(min_length=1, max_length=30)


class FormSpec(StrictModel):
    """Recorded steps that sent a wrong value. The test passes when the form refuses it."""
    kind: Literal["form"] = "form"
    path: str
    form_index: int = 0
    steps: list[RegressionStep] = Field(min_length=1, max_length=100)
    requirement: str = Field(max_length=500)


class PageSpec(StrictModel):
    """Repeat one automated page check. With a rule, only that problem fails the test."""
    kind: Literal["page"] = "page"
    path: str
    viewport: Literal["desktop", "tablet", "mobile"] = "desktop"
    check: AuditCheck
    rule: str = ""
    target: str = Field(default="", max_length=400)


AnySpec = BrowserSpec | ApiSpec | FormSpec | PageSpec
CaseSpec = Annotated[AnySpec, Field(discriminator="kind")]
SPEC: TypeAdapter[AnySpec] = TypeAdapter(CaseSpec)


def max_risk(first: Risk, second: Risk) -> Risk:
    return max(first, second, key=RISKS.index)


def spec_risk(spec: AnySpec) -> Risk:
    """The lowest risk this test can have. A person may raise it but never lower it."""
    if isinstance(spec, PageSpec):
        return "read_only"
    if isinstance(spec, FormSpec):
        return "state_changing"
    if isinstance(spec, ApiSpec):
        methods = {item.method for item in spec.requests if not item.read_only}
        if "DELETE" in methods:
            return "destructive"
        return "read_only" if methods <= SAFE_METHODS else "state_changing"
    risk: Risk = "read_only"
    for step in spec.steps:
        if step.action in {"click", "press"}:
            words = " ".join((step.target.name, step.target.text, step.target.label))
            risk = max_risk(risk, "destructive" if DESTRUCTIVE_NAME.search(words)
                            else "state_changing")
        elif step.action == "open_link":
            # Links in messages usually confirm or reset something.
            risk = max_risk(risk, "state_changing")
        elif step.action in {"fill", "select", "check", "uncheck", "choose", "upload", "code"}:
            risk = max_risk(risk, "low")
    return risk


def refusal(
    risk: Risk, kind: str, environment_writes: bool, run_writes: bool, run_destructive: bool,
) -> str | None:
    """Why a test may not run here. None means that it may."""
    if risk == "read_only":
        return None
    if not environment_writes:
        return "This environment only allows tests that change nothing"
    if not run_writes:
        return "This run was started without permission to change data"
    if risk == "destructive":
        if kind == "production":
            return "Tests that delete or pay for something never run in production"
        if not run_destructive:
            return "This test may delete or pay for something. Allow that when you start the run"
    return None


class Hooks(StrictModel):
    """Saved tests that prepare something before, and tidy up after. Cleanup always runs."""
    setup: list[str] = Field(default_factory=list, max_length=10)
    cleanup: list[str] = Field(default_factory=list, max_length=10)


class InboxInput(StrictModel):
    """Where one-time codes arrive. The secret `mailbox_authorization` is sent when it is set."""
    kind: Literal["none", "mailpit"] = "none"
    url: str = Field(default="", max_length=2048)
    timeout_seconds: int = Field(default=30, ge=1, le=120)

    @model_validator(mode="after")
    def complete(self) -> "InboxInput":
        if self.kind != "none" and not self.url:
            raise ValueError("Enter the address of the mailbox")
        return self


class Login(StrictModel):
    """How a test signs in as one kind of user. Values stay in the secrets of the environment."""
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$")
    # header: a token or API key. session: a saved browser login. test: a test that signs in.
    kind: Literal["header", "basic", "session", "test"]
    header: str = Field(default="Authorization", pattern=r"^[A-Za-z0-9-]{1,60}$")
    prefix: str = Field(default="", max_length=40)
    # Name of the secret that holds the token or the password.
    secret: str = Field(default="", max_length=60)
    username: str = Field(default="", max_length=200)
    session: str = Field(default="", pattern=r"^([a-f0-9]{32})?$")
    case_id: str = Field(default="", max_length=36)

    @model_validator(mode="after")
    def complete(self) -> "Login":
        needed = {"header": self.secret, "basic": self.username and self.secret,
                  "session": self.session, "test": self.case_id}[self.kind]
        if not needed:
            raise ValueError(f"The login {self.name} is not complete")
        return self


class CaseInput(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    feature: str = Field(default="", max_length=120)
    priority: Priority = "medium"
    risk: Risk | None = None
    tags: list[str] = Field(default_factory=list, max_length=20)
    requirements: list[str] = Field(default_factory=list, max_length=50)
    status: CaseStatus = "approved"
    status_reason: str = Field(default="", max_length=500)
    hooks: Hooks = Field(default_factory=Hooks)
    spec: CaseSpec


class CaseUpdate(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    feature: str | None = Field(default=None, max_length=120)
    priority: Priority | None = None
    risk: Risk | None = None
    tags: list[str] | None = Field(default=None, max_length=20)
    requirements: list[str] | None = Field(default=None, max_length=50)
    status: CaseStatus | None = None
    status_reason: str | None = Field(default=None, max_length=500)
    hooks: Hooks | None = None
    spec: CaseSpec | None = None
    note: str = Field(default="", max_length=500)


class EnvironmentInput(StrictModel):
    name: str = Field(min_length=1, max_length=60)
    kind: EnvironmentKind = "development"
    base_url: str = Field(min_length=1, max_length=2048)
    api_url: str | None = Field(default=None, max_length=2048)
    variables: dict[str, str] = Field(default_factory=dict, max_length=50)
    # Null keeps the saved value. `authorization` is sent with authenticated API requests.
    secrets: dict[str, str | None] = Field(default_factory=dict, max_length=30)
    allow_writes: bool = False
    # Only administrators and owners of the workspace may start tests here.
    restricted: bool = False
    # Run once for each run, around all of its tests.
    hooks: Hooks = Field(default_factory=Hooks)
    inbox: InboxInput = Field(default_factory=InboxInput)
    logins: list[Login] = Field(default_factory=list, max_length=20)

    @field_validator("logins")
    @classmethod
    def unique(cls, logins: list[Login]) -> list[Login]:
        if len({item.name for item in logins}) < len(logins):
            raise ValueError("Each login needs its own name")
        return logins


class SavedTestsRequest(StrictModel):
    """Run saved tests. Give a suite, some tests, or neither for every approved test."""
    kind: Literal["tests"] = "tests"
    project_id: str
    objective: str = Field(default="Run saved tests", min_length=1, max_length=2000)
    suite_id: str | None = None
    case_ids: list[str] = Field(default_factory=list, max_length=200)
    environment_id: str | None = None
    allow_writes: bool = False
    allow_destructive: bool = False
    credential_reference: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    concurrency: int = Field(default=1, ge=1, le=4)
    # Which browser tests keep a video. `always` also keeps a Playwright trace, except for tests
    # that sign in or use secrets, because a trace holds everything that was typed and received.
    evidence: Literal["failures", "always", "never"] = Field(default_factory=lambda: "failures")
    # Set by the service, so that history shows what started the run.
    trigger: Literal["manual", "api", "schedule", "verification"] = "manual"
    # What was tested, when a CI job knows.
    revision: str = Field(default="", max_length=100)
    branch: str = Field(default="", max_length=250)
    budget: Budget = Field(default_factory=lambda: Budget(max_tools=400, max_seconds=600))
