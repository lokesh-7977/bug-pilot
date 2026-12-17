"""Run saved tests: permission, isolated execution, independent repetition, and what it means."""
import asyncio
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from playwright.async_api import Error as PlaywrightError
from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.api_tests import ApiClient
from bugpilot_core.audit import Auditor
from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.browser_tests import BrowserCase, Evidence
from bugpilot_core.budget import BudgetExceeded, Meter
from bugpilot_core.cases import (
    SPEC,
    AnySpec,
    ApiSpec,
    BrowserSpec,
    FormSpec,
    Hooks,
    PageSpec,
    SavedTestsRequest,
    refusal,
)
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, RunRequest
from bugpilot_core.database import (
    Case,
    Execution,
    FindingRecord,
    HealingEvent,
    Project,
    RunInput,
    Store,
    Suite,
    SuiteCase,
    now,
)
from bugpilot_core.environments import (
    MissingVariable,
    Scope,
    UnknownLogin,
    join,
    scope,
    without_origin,
)
from bugpilot_core.finding_store import OPEN, observe, set_status
from bugpilot_core.inbox import CodeMissing
from bugpilot_core.regression import compile_regression, execute_regression
from bugpilot_core.reliability import classify_failure, digest, normalize_text
from bugpilot_core.security import PolicyError, SiteNotFound
from bugpilot_core.sessions import load_storage_state, state_cipher

# An error page has no contrast problems, so these checks say nothing about a page that failed.
NEEDS_WORKING_PAGE = {"accessibility", "responsive", "links", "controls"}
MAX_ATTEMPTS = 2
# How long a run waits for a person to enter a code.
ANSWER_SECONDS = 180
# Cleanup has its own allowance, because it also runs when the allowance of the run is used up.
CLEANUP = Budget(max_tools=100, max_seconds=25)


@dataclass(frozen=True)
class Planned:
    """A test as it was when the run started. Later edits do not change a run in progress."""
    id: str
    title: str
    version: int
    risk: Any
    feature: str
    finding_id: str | None
    spec: AnySpec
    hooks: Hooks = field(default_factory=Hooks)


def planned(case: Case) -> Planned:
    return Planned(case.id, case.title, case.version, case.risk, case.feature, case.finding_id,
                   SPEC.validate_python(case.spec), Hooks.model_validate(case.hooks or {}))


class NothingToRun(ValueError):
    pass


def select_cases(session: Session, request: SavedTestsRequest) -> list[Case]:
    """Chosen tests run in any state but rejected. A suite or a whole project needs approval."""
    query = select(Case).where(Case.project_id == request.project_id)
    if request.case_ids:
        query = query.where(Case.id.in_(request.case_ids), Case.status != "rejected")
    else:
        query = query.where(Case.status == "approved")
        if request.suite_id:
            query = query.join(SuiteCase, SuiteCase.case_id == Case.id).where(
                SuiteCase.suite_id == request.suite_id).order_by(SuiteCase.position)
    return list(session.scalars(query.order_by(Case.created_at).limit(200)))


class Worker:
    """One isolated browser and API client. They start when the first test needs them."""

    def __init__(self, runner: "TestSession", number: int, meter: Meter | None = None):
        self.runner, self.number = runner, number
        self.meter = meter or runner.meter
        self.browser: BrowserRuntime | None = None
        self.api: ApiClient | None = None

    async def runtime(self) -> BrowserRuntime:
        if self.browser is None:
            runner = self.runner
            browser = BrowserRuntime(
                runner.settings, runner.scope.base_url, self.meter, runner.directory,
                storage_state=runner.storage_state, live=self.number == 0,
            )
            self.browser = await browser.__aenter__()
        return self.browser

    async def client(self) -> ApiClient:
        if self.api is None:
            api = ApiClient(self.runner.settings, self.runner.scope, self.meter)
            self.api = await api.__aenter__()
        return self.api

    async def close(self) -> None:
        for item in (self.browser, self.api):
            if item:
                await item.__aexit__(None, None, None)

    async def attempt(self, case: Planned, name: str, values: dict[str, str]) -> dict:
        spec = case.spec
        if case.risk != "read_only":
            self.runner.emit("write_intent", {"execution": f"saved:{name}", "step": 0})
        if isinstance(spec, ApiSpec):
            return await (await self.client()).run(spec, values)
        if isinstance(spec, BrowserSpec):
            state, headers = await self.runner.sign_in(self, spec.login)
            browser = await self.runtime()
            browser.storage_state, browser.headers = state, headers
            return await self.browser_case(browser, case).run(spec, name, values)
        browser = await self.runtime()
        browser.storage_state, browser.headers = self.runner.storage_state, {}
        if isinstance(spec, FormSpec):
            return await self.form(browser, spec, name)
        return await self.page(browser, spec, name)

    def browser_case(self, browser: BrowserRuntime, case: Planned) -> BrowserCase:
        runner = self.runner
        assert isinstance(case.spec, BrowserSpec)
        wanted = runner.request.evidence
        return BrowserCase(
            browser, runner.scope,
            runner.settings.artifact_dir / "baselines" / case.id / case.spec.viewport,
            Evidence(wanted, wanted == "always"), runner.ask_person)

    async def form(self, browser: BrowserRuntime, spec: FormSpec, name: str) -> dict:
        path = self.runner.directory / f"{name}.py"
        path.write_text(compile_regression(
            join(self.runner.scope.base_url, spec.path), spec.form_index, spec.steps,
            spec.requirement), encoding="utf-8")
        self.meter.tool("regression")
        status = await execute_regression(
            path, min(40, max(1, self.meter.remaining_seconds)), browser.gate.address,
            browser.launch_args,
        )
        result = {"script": path.name, "steps": [{
            "name": "Send the recorded wrong value", "asserts": True,
            "status": {"passed": "passed", "failed_as_expected": "failed"}.get(status, "blocked"),
        }]}
        if status == "passed":
            return {**result, "status": "passed"}
        if status == "failed_as_expected":
            return {**result, "status": "failed", "signature": "accepted",
                    "expected": "The form refuses the wrong value",
                    "actual": "The form accepted the wrong value",
                    "reason": "The form accepted the wrong value"}
        return {**result, "status": "blocked", "reason":
                "The form could not be completed. It may have changed, or need a login"}

    async def page(self, browser: BrowserRuntime, spec: PageSpec, name: str) -> dict:
        auditor = Auditor(browser, RunRequest(
            project_id=self.runner.request.project_id, objective="Saved check",
            audits=[spec.check]), lambda *_: None)
        url = join(self.runner.scope.base_url, spec.path)
        found = await auditor.observe(url, spec.viewport, {spec.check}, name)
        label = spec.rule or spec.check
        result: dict = {"screenshot": f"{name}.png", "steps": [
            {"name": f"Open {spec.path}", "status": "passed"},
            {"name": f"Check {label}", "status": "passed", "asserts": True},
        ]}
        status = browser.last_status or 0
        if status >= 400 and spec.check in NEEDS_WORKING_PAGE:
            return {**result, "status": "blocked", "reason": f"The page answered HTTP {status}"}
        wanted = normalize_text(without_origin(spec.target))
        problems = [item for item in found if (not spec.rule or item.rule == spec.rule) and (
            not wanted or normalize_text(without_origin(item.target)) == wanted)]
        if not problems:
            return {**result, "status": "passed"}
        first = problems[0]
        result["steps"][1]["status"] = "failed"
        return {**result, "status": "failed", "signature": first.rule, "reason": first.detail,
                "expected": f"The check {label} finds no problem", "actual": first.detail,
                "observation": first.model_dump()}


def category(spec: AnySpec) -> str:
    if isinstance(spec, PageSpec):
        return spec.check
    return {"api": "api", "form": "form_validation"}.get(spec.kind, "functional")


class TestSession:
    __test__ = False

    def __init__(
        self, run_id: str, project: Project, request: SavedTestsRequest, settings: Settings,
        store: Store, emit: Callable[[str, dict], None], control: Callable[[], str],
    ):
        self.run_id, self.project, self.request = run_id, project, request
        self.settings, self.store, self.emit, self.control = settings, store, emit, control
        self.meter = Meter(request.budget)
        self.directory: Path = settings.artifact_dir / run_id
        self.storage_state: Any = None
        self.stop = ""
        # Tests that change data take turns, so that they cannot disturb each other.
        self.writing = asyncio.Lock()
        # Logins that a test performed, once for each run.
        self.signing_in = asyncio.Lock()
        self.signed_in: dict[str, Any] = {}
        # Values from the setup tests of the run, and what those tests ended with.
        self.shared: dict[str, str] = {}
        self.fixtures: list[dict] = []
        with store.session() as session:
            self.scope: Scope = scope(session, settings, project, request.environment_id)
            self.cases = [planned(case) for case in select_cases(session, request)]
            suite = session.get(Suite, request.suite_id) if request.suite_id else None
            around = Hooks.model_validate((suite.hooks if suite else None) or {})
            self.hooks = Hooks(setup=[*self.scope.hooks.setup, *around.setup][:10],
                               cleanup=[*around.cleanup, *self.scope.hooks.cleanup][:10])
            self.helpers = self.load_helpers(session)
            self.done = {row.case_id for row in session.scalars(
                select(Execution).where(Execution.run_id == run_id))}

    def load_helpers(self, session: Session) -> dict[str, Planned]:
        """Tests that other tests need: setup, cleanup and signing in. Only approved ones."""
        hooks = [self.hooks, *(case.hooks for case in self.cases)]
        ids = {one for item in hooks for one in (*item.setup, *item.cleanup)}
        ids |= {login.case_id for login in self.scope.logins if login.case_id}
        rows = session.scalars(select(Case).where(
            Case.id.in_(ids), Case.project_id == self.project.id, Case.status == "approved"))
        return {row.id: planned(row) for row in rows}

    async def sign_in(self, worker: Worker, name: str) -> tuple[Any, dict[str, str]]:
        """The browser state and the headers of one kind of user."""
        if not name:
            return self.storage_state, {}
        login = self.scope.login(name)
        if login.kind in {"header", "basic"}:
            return None, self.scope.headers(login)
        async with self.signing_in:
            if name not in self.signed_in:
                self.signed_in[name] = (
                    load_storage_state(self.settings, self.project.id, login.session,
                                       self.project.url)
                    if login.kind == "session" else await self.perform_login(worker, name,
                                                                             login.case_id))
        return self.signed_in[name], {}

    async def perform_login(self, worker: Worker, name: str, case_id: str) -> Any:
        case = self.helpers.get(case_id)
        if case is None or not isinstance(case.spec, BrowserSpec):
            raise UnknownLogin(f"The login {name} needs an approved browser test that signs in")
        if case.spec.login:
            raise UnknownLogin(f"The test that signs in as {name} must not need a login itself")
        if reason := self.refused(case):
            raise UnknownLogin(f"The login {name} cannot be used. {reason}")
        browser = await worker.runtime()
        browser.storage_state, browser.headers = None, {}
        steps = worker.browser_case(browser, case)
        result = await steps.run(case.spec, f"login-{case.id}",
                                 {**self.scope.values(), **self.shared})
        self.note_fixture(case, "login", result)
        if result["status"] != "passed" or not steps.signed_in:
            raise UnknownLogin(f"The test that signs in as {name} did not pass: "
                               f"{result.get('reason', result['status'])}")
        return steps.signed_in

    async def ask_person(self, title: str) -> str:
        """Show a question in the dashboard and wait. The answer is stored encrypted, then erased."""
        cipher = state_cipher(self.settings)
        with self.store.session.begin() as session:
            row = RunInput(run_id=self.run_id, title=title[:200],
                           expires_at=now() + timedelta(seconds=ANSWER_SECONDS))
            session.add(row)
            session.flush()
            number, expires = row.id, row.expires_at
        self.emit("input_needed", {"input_id": number, "title": title[:200]})

        def look() -> tuple[str, str | None]:
            with self.store.session.begin() as session:
                row = session.get(RunInput, number, with_for_update=True)
                if row is None:
                    return "expired", None
                value = row.value
                if row.status == "given":
                    row.status, row.value = "used", None
                    return "given", value
                if now() > expires or self.control() == "cancel_requested":
                    row.status, row.value = "expired", None
                return row.status, None

        while True:
            await asyncio.sleep(1)
            self.meter.check()
            status, value = await asyncio.to_thread(look)
            if status == "given" and value:
                return cipher.decrypt(value.encode()).decode()
            if status == "expired":
                raise CodeMissing("Nobody entered the code in time")

    def refused(self, case: Planned) -> str | None:
        return refusal(case.risk, self.scope.kind, self.scope.allow_writes,
                       self.request.allow_writes, self.request.allow_destructive)

    def note_fixture(self, case: Planned, stage: str, result: dict, for_case: str = "") -> None:
        entry = {"case_id": case.id, "title": case.title, "stage": stage,
                 "status": result["status"], "reason": result.get("reason"), "for_case": for_case}
        self.fixtures.append(entry)
        self.emit("fixture_result", entry)

    async def helper(
        self, worker: Worker, case_id: str, stage: str, values: dict[str, str], name: str,
        for_case: str = "",
    ) -> str | None:
        """Run one setup or cleanup test. Returns the problem, if there is one."""
        case = self.helpers.get(case_id)
        if case is None:
            return f"A {stage} test is missing or not approved"
        reason = self.refused(case)
        result = {"status": "blocked", "reason": reason} if reason else await self.safely(
            worker, case, f"{name}-{stage}-{case.id}", values)
        self.note_fixture(case, stage, result, for_case)
        return None if result["status"] == "passed" else (
            f"The {stage} test “{case.title}” did not pass: "
            f"{result.get('reason') or result['status']}")

    async def prepare(self) -> str | None:
        """Run the setup tests of the environment and the suite, once for this run."""
        if not self.hooks.setup or self.done.issuperset(case.id for case in self.cases):
            return None
        worker, values = Worker(self, 0), self.scope.values()
        made = dict(values)
        try:
            for case_id in self.hooks.setup:
                if problem := await self.helper(worker, case_id, "setup", made, "run"):
                    return problem
        except BudgetExceeded as exc:
            self.stop = str(exc)
            return self.stop
        finally:
            await worker.close()
            # Every test makes its own addresses and numbers. Only results are shared.
            self.shared = {key: value for key, value in made.items() if values.get(key) != value}
        return None

    async def tidy(self, ids: list[str], values: dict[str, str], name: str,
                   for_case: str = "") -> list[str]:
        """Cleanup always runs, also after a failure, a cancellation or a used-up allowance."""
        if not ids:
            return []
        worker, problems = Worker(self, 0, Meter(CLEANUP)), []
        try:
            async with asyncio.timeout(CLEANUP.max_seconds):
                for case_id in ids:
                    if problem := await self.helper(worker, case_id, "cleanup", values, name,
                                                    for_case):
                        problems.append(problem)
        except (BudgetExceeded, TimeoutError):
            problems.append("Cleanup took too long and was stopped")
        finally:
            await worker.close()
        return problems

    async def run(self, prior_usage: dict | None = None) -> dict:
        self.meter.restore(prior_usage or {})
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.request.credential_reference:
            self.storage_state = load_storage_state(
                self.settings, self.project.id, self.request.credential_reference,
                self.project.url)
        queue: asyncio.Queue[Planned] = asyncio.Queue()
        for case in self.cases:
            if case.id not in self.done:
                queue.put_nowait(case)
        self.emit("tests_planned", {
            "environment": self.scope.name, "concurrency": self.request.concurrency,
            "tests": [{"case_id": c.id, "title": c.title, "kind": c.spec.kind} for c in self.cases],
        })
        try:
            if problem := await self.prepare():
                while not self.stop and not queue.empty():
                    self.record(queue.get_nowait(), {
                        "status": "blocked", "reason": problem, "steps": []}, 0)
            await self.work_through(queue)
        finally:
            await self.tidy(self.hooks.cleanup, {**self.scope.values(), **self.shared}, "run")
        if self.stop != "paused":
            while not queue.empty():
                case = queue.get_nowait()
                self.record(case, {"status": "skipped", "steps": [],
                                   "reason": self.stop or "The run ended before this test"}, 0)
        return self.report()

    async def work_through(self, queue: "asyncio.Queue[Planned]") -> None:
        workers = [asyncio.create_task(self.work(number, queue))
                   for number in range(min(self.request.concurrency, max(1, queue.qsize())))]
        try:
            await asyncio.gather(*workers)
        finally:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    async def work(self, number: int, queue: "asyncio.Queue[Planned]") -> None:
        worker = Worker(self, number)
        try:
            while not self.stop and not queue.empty():
                state = await asyncio.to_thread(self.control)
                if state in {"pause_requested", "cancel_requested"}:
                    self.stop = "paused" if state == "pause_requested" else "The run was cancelled"
                    return
                case = queue.get_nowait()
                self.emit("test_started", {"case_id": case.id, "title": case.title, "agent": number})
                started = time.monotonic()
                try:
                    result = await self.judge(worker, case)
                except BudgetExceeded as exc:
                    self.stop = str(exc)
                    result = {"status": "skipped", "reason": str(exc), "steps": []}
                self.record(case, result, round((time.monotonic() - started) * 1000))
        finally:
            await worker.close()

    async def judge(self, worker: Worker, case: Planned) -> dict:
        if reason := self.refused(case):
            return {"status": "blocked", "reason": reason, "steps": []}
        around = [self.helpers[one] for one in (*case.hooks.setup, *case.hooks.cleanup)
                  if one in self.helpers]
        if all(item.risk == "read_only" for item in (case, *around)):
            return await self.repeat(worker, case)
        async with self.writing:
            return await self.repeat(worker, case)

    async def repeat(self, worker: Worker, case: Planned) -> dict:
        """A failure counts when a second, separate attempt fails in the same way."""
        first = await self.surrounded(worker, case, f"test-{case.id}")
        if first["status"] != "failed" or case.risk == "destructive":
            return first
        self.emit("test_repeated", {"case_id": case.id, "title": case.title})
        second = await self.surrounded(worker, case, f"test-{case.id}-again")
        pictures = [item for item in (first.get("screenshot"), second.get("screenshot")) if item]
        if second["status"] == "failed" and second.get("signature") == first.get("signature"):
            return {**second, "confirmed": True, "screenshots": pictures}
        return {**first, "status": "inconclusive", "flaky": True, "screenshots": pictures,
                "reason": f"It failed once ({first.get('reason')}) and then "
                          + ("passed" if second["status"] == "passed"
                             else f"ended differently ({second.get('reason')})")}

    async def surrounded(self, worker: Worker, case: Planned, name: str) -> dict:
        """One attempt with its own setup and cleanup. They share made-up values and results."""
        values = {**self.scope.values(), **self.shared}
        problems: list[str] = []
        try:
            for case_id in case.hooks.setup:
                if problem := await self.helper(worker, case_id, "setup", values, name, case.id):
                    return {"status": "blocked", "reason": problem, "steps": []}
            result = await self.safely(worker, case, name, values)
        finally:
            problems = await self.tidy(case.hooks.cleanup, values, name, case.id)
        return {**result, "notes": [*result.get("notes", []), *problems]} if problems else result

    async def safely(
        self, worker: Worker, case: Planned, name: str, values: dict[str, str],
    ) -> dict:
        try:
            return await worker.attempt(case, name, values)
        except BudgetExceeded:
            raise
        except (SiteNotFound, PolicyError, UnknownLogin, MissingVariable) as exc:
            return {"status": "blocked", "reason": str(exc), "steps": []}
        except PlaywrightError as exc:
            return {"status": "blocked", "steps": [],
                    "reason": f"The page could not be tested ({classify_failure(exc)})"}

    def record(self, case: Planned, result: dict, milliseconds: int) -> None:
        healed, prints = result.pop("healed", []), result.pop("fingerprints", {})
        detail = {key: value for key, value in result.items() if key != "status"}
        with self.store.session.begin() as session:
            session.add(Execution(
                run_id=self.run_id, case_id=case.id, case_version=case.version,
                status=result["status"], flaky=bool(result.get("flaky")),
                duration_ms=milliseconds, detail=detail,
            ))
            for item in healed if result["status"] == "passed" else []:
                known = session.scalar(select(HealingEvent.id).where(
                    HealingEvent.case_id == case.id, HealingEvent.step == item["step"],
                    HealingEvent.status == "proposed").limit(1))
                if known is None:
                    session.add(HealingEvent(case_id=case.id, case_version=case.version,
                                             run_id=self.run_id, **item))
            row = session.get(Case, case.id, with_for_update=True)
            if row and prints and result["status"] == "passed" and not healed:
                self.remember(row, case, prints)
            finding = self.conclude(session, case, result)
        self.emit("test_result", {
            "case_id": case.id, "title": case.title, "status": result["status"],
            "reason": result.get("reason"), "healed": len(healed), "duration_ms": milliseconds,
            "finding_id": finding, "screenshot": result.get("screenshot"),
        })

    @staticmethod
    def remember(row: Case, case: Planned, prints: dict[int, dict]) -> None:
        """Keep what the elements look like now. This does not change what the test does."""
        if row.version != case.version:
            return
        spec = {**row.spec, "steps": [dict(step) for step in row.spec["steps"]]}
        for number, seen in prints.items():
            spec["steps"][number]["fingerprint"] = seen
        row.spec = spec

    def conclude(self, session: Session, case: Planned, result: dict) -> str | None:
        """A passing test resolves its finding. A confirmed failure opens or reopens one."""
        status = result["status"]
        record = session.get(FindingRecord, case.finding_id) if case.finding_id else None
        where = f"Test “{case.title}” in {self.scope.name}"
        if status == "passed":
            if record and record.status in OPEN | {"not_reproduced"}:
                set_status(session, record, "resolved", "bugpilot", f"{where} passed", self.run_id)
            return record.id if record else None
        if status != "failed":
            return record.id if record else None
        if record:
            record.last_run_id, record.occurrences = self.run_id, record.occurrences + 1
            record.last_seen = now()
            checked = record.verify_run_id == self.run_id and record.stage == "fix_submitted"
            if record.status == "resolved" or checked and record.status in OPEN:
                set_status(session, record, "reopened", "bugpilot", f"{where} failed again",
                           self.run_id)
            elif record.status not in {"verified", "reopened", "false_positive", "ignored"}:
                set_status(session, record, "verified", "bugpilot", f"{where} failed twice",
                           self.run_id)
            return record.id
        confirmed = bool(result.get("confirmed"))
        found = observe(session, self.project.id, self.run_id, {
            "id": digest(["case", case.id, result.get("signature")]),
            "title": f"{case.title}: {result.get('reason', 'failed')}"[:200],
            "status": "verified" if confirmed else "unverified",
            "severity": "high" if case.risk != "read_only" else "medium",
            "confidence": "high" if confirmed else "medium",
            "expected": result.get("expected", ""), "actual": result.get("actual", ""),
            "source": f"Saved test “{case.title}”, version {case.version}",
            "expectation_source": "saved_test",
            "category": category(case.spec),
            "page_url": self.scope.api_url if case.spec.kind == "api" else self.scope.base_url,
            "reproduction_steps": [step["name"] for step in result.get("steps", [])],
            "verification": {"attempts": 2 if confirmed else 0, "reproduced": confirmed,
                             "reproductions": 2 if confirmed else 0},
            "case_id": case.id, "screenshots": result.get("screenshots", []), "evidence": [],
        })
        row = session.get(Case, case.id)
        if row and row.finding_id is None:
            row.finding_id = found.id
        return found.id

    def report(self) -> dict:
        with self.store.session() as session:
            rows = list(session.scalars(
                select(Execution).where(Execution.run_id == self.run_id)))
        counts = Counter(row.status for row in rows)
        budget = "budget" in self.stop.lower()
        status = ("paused" if self.stop == "paused" else "cancelled" if "cancel" in self.stop
                  else "budget_exhausted" if budget else "completed")
        return {
            "kind": "tests", "status": status, "error": self.stop if budget else None,
            "environment": self.scope.name, "environment_id": self.scope.id,
            "fixtures": self.fixtures,
            "tests": {"total": len(self.cases), "flaky": sum(row.flaky for row in rows),
                      **{name: counts.get(name, 0) for name in
                         ("passed", "failed", "blocked", "inconclusive", "skipped")}},
            "tools": self.meter.tools, "usage": self.meter.snapshot(), "model_calls": 0,
            "tokens": 0, "estimated_cost_usd": 0.0, "provider": "saved-tests",
            "elapsed_seconds": round(self.meter.elapsed, 2),
        }


async def run_saved_tests(
    run_id: str, project: Project, request: SavedTestsRequest, settings: Settings, store: Store,
    emit: Callable[[str, dict], None], control: Callable[[], str] = lambda: "running",
    resume_report: dict | None = None,
) -> dict:
    session = TestSession(run_id, project, request, settings, store, emit, control)
    if not session.cases:
        raise NothingToRun("There are no approved tests to run")
    prior = (resume_report or {}).get("usage")
    remaining = request.budget.max_seconds - float((prior or {}).get("elapsed_seconds", 0))
    try:
        async with asyncio.timeout(max(1, remaining)):
            return await session.run(prior)
    except TimeoutError:
        session.stop = "Runtime budget exhausted"
        return session.report()
