import asyncio
import re
from collections import Counter
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import StorageState
from pydantic import ValidationError

from bugpilot_core import workflows as flow
from bugpilot_core.audit import Auditor
from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.budget import BudgetExceeded, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Dataset, FieldInfo, Finding, FormInfo, Outcome, RunRequest
from bugpilot_core.data import adapt_observed_constraints, generate
from bugpilot_core.findings import (
    Candidate,
    classify_reproduction,
    form_steps,
    scenario_candidates,
)
from bugpilot_core.model import ModelError, ModelPlanner, Planner
from bugpilot_core.navigation import NavigationMemory
from bugpilot_core.regression import compile_regression, execute_regression
from bugpilot_core.reliability import (
    ActionLedger,
    StaleFormError,
    browser_crashed,
    classify_failure,
)
from bugpilot_core.search import SearchTests, is_search
from bugpilot_core.security import PolicyError, redact_text
from bugpilot_core.sessions import load_storage_state

NOT_EXECUTED = {"stale", "blocked", "uncertain"}
# When testing a whole site: tests for each form, and the share of the budget after which no new
# form test starts, so that the page checks are done as well.
WHOLE_PER_FORM, FORMS_UNTIL = 12, 0.65
# One workflow gets an equal share of the time that is left for forms and searches, within these
# limits in seconds. So a single slow form cannot use up the run.
LEAST_SHARE, LARGEST_SHARE = 60, 420
MAX_SEARCHES = 12
SHARE_USED = "The share of the time for this workflow was used up"


def _terms(value: str | None) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]{3,}", (value or "").casefold())
            if word not in {"the", "and", "for", "with", "from", "that", "this"}}


class State(TypedDict):
    forms: list[dict]
    # Forms exactly as discovered. `forms` may later carry adapted constraints, which would no
    # longer match the live page when a resumed run re-identifies its forms.
    observed_forms: list[dict]
    pages: list[str]
    app_map: dict
    datasets: list[dict]
    completed: list[str]
    scenario_results: list[dict]
    outcomes: list[dict]
    findings: list[dict]
    audit: dict
    selected: str | None
    plan: list[str]
    stop: str
    failures: int
    recovery_attempts: int
    failure_classes: dict[str, int]
    action_counts: dict[str, int]
    seen_results: list[str]
    no_progress: int
    usage: dict
    # Where a test of the whole site goes on looking around after it tested a form.
    looking: dict
    # The queue, the rows of all value tables, and the one workflow that is being worked on.
    workflows: list[dict]
    cases: list[dict]
    active: str | None
    # What the graph does next: begin, execute, close, look_further, audit or end.
    step: str


def scenario_status(dataset: Dataset, outcome: Outcome, tested: str = "") -> str:
    """`tested` is the label of the field with the wrong value."""
    if any(" 5" in write[:10] for write in outcome.writes):
        outcome.note = f"The server failed. {outcome.note}".strip()
        return "failed"
    if dataset.fault:
        return "failed" if outcome.accepted else "passed" if outcome.rejected else "inconclusive"
    if dataset.expected == "handle":
        return "passed" if outcome.accepted or outcome.rejected else "inconclusive"
    named = {*outcome.field_errors, *outcome.invalid_fields} - {"The form"}
    if dataset.expected == "reject" and outcome.rejected and named and tested and tested not in named:
        outcome.note = f"Refused because of other fields. {outcome.note}".strip()
        return "inconclusive"
    if outcome.accepted and outcome.persisted is False:
        return "inconclusive"  # The page reports success, but the record is not there.
    if dataset.category == "positive" and outcome.rejected:
        # Only the application knows all its rules. Not finding a value that it takes is no defect.
        return "inconclusive"
    expected, opposite = (
        (outcome.accepted, outcome.rejected) if dataset.expected == "accept"
        else (outcome.rejected, outcome.accepted)
    )
    if expected:
        return "passed"
    # A valid dataset that never reached some fields says nothing about the application.
    if opposite and not (dataset.expected == "accept" and outcome.skipped_fields):
        return "failed"
    return "inconclusive"


async def run_agent(
    run_id: str,
    url: str,
    request: RunRequest,
    settings: Settings,
    emit: Callable[[str, dict], None],
    cancelled: Callable[[], bool] = lambda: False,
    planner: Planner | None = None,
    checkpointer: Any = None,
    control: Callable[[], str] = lambda: "running",
    resume_report: dict | None = None,
    retrieve_context: Callable[[str], list[dict]] | None = None,
    requirements: list[dict] | None = None,
    navigation: NavigationMemory | None = None,
) -> dict:
    meter = Meter(request.budget)
    recovering = bool(resume_report and resume_report.get("recover_graph"))
    reserved: set[str] = set()
    if recovering:
        if not request.whole_site or checkpointer is None or not resume_report:
            raise ValueError("Recovery requires a durable whole-site checkpoint")
        checkpoint = await checkpointer.aget({"configurable": {"thread_id": run_id}})
        if not checkpoint or "usage" not in checkpoint["channel_values"]:
            raise ValueError("Recovery checkpoint is missing")
        reserved = set(resume_report.get("reserved", []))
        resume_report = checkpoint["channel_values"]
    if resume_report:
        meter.restore(resume_report.get("usage", {}))
    directory = settings.artifact_dir / run_id
    budget = request.budget
    max_datasets = budget.max_scenarios * 12
    whole = request.whole_site
    state: State = {
        "forms": [],
        "observed_forms": [],
        "pages": [],
        "app_map": {},
        "datasets": [],
        "completed": [],
        "scenario_results": [],
        "outcomes": [],
        "findings": [],
        "audit": {},
        "plan": [],
        "failures": 0,
        "recovery_attempts": 0,
        "failure_classes": {},
        "action_counts": {},
        "seen_results": [],
        "no_progress": 0,
        "selected": None,
        "stop": "",
        "usage": meter.snapshot(),
        "looking": {},
        "workflows": [],
        "cases": [],
        "active": None,
        "step": "",
    }
    if resume_report:
        for key in state:
            if key in resume_report:
                state[key] = resume_report[key]
    ledger = ActionLedger(budget.max_repeated_state_actions, state["action_counts"])
    relaunches = 0
    error: str | None = None
    status = "completed"
    provider: Planner | None = planner

    # Forms that are not sent, each with the reason.
    alone: dict[int, str] = {}

    alike_forms: Counter[tuple] = Counter()
    judged: set[int] = set()

    def leave_alone(browser: BrowserRuntime, note: bool = True) -> None:
        """Forms that a test of the whole site does not send, each with its reason in the map."""
        seen = alike_forms
        for form in browser.forms:
            if form.index in judged:
                continue
            judged.add(form.index)
            alike = (form.submit_label, form.text[:500], len(form.fields))
            seen[alike] += 1
            reason = browser.why_not_sent(form)
            if not reason and seen[alike] > 1:
                reason = "the same form was found on another page"
            if reason:
                alone[form.index] = reason
                if note:
                    browser.note_untested(form, reason)

    searches: dict[str, SearchTests] = {}

    def active(state: State) -> dict | None:
        return next((item for item in state["workflows"] if item["id"] == state["active"]), None)

    def rows_of(state: State, item: dict) -> list[dict]:
        return [entry for entry in state["cases"] if entry["workflow"] == item["id"]]

    def replaced(items: list[dict], *changed: dict) -> list[dict]:
        new = {item["id"]: item for item in changed}
        return [new.pop(item["id"], item) for item in items] + list(new.values())

    def add_workflows(state: State, forms: list[FormInfo], app_map: dict, alone: dict[int, str]) -> list[dict]:
        """Queue what was found: searches of a page before its forms."""
        queue = list(state["workflows"])
        known = {(item["kind"], item["ref"]) for item in queue}
        labels = {(BrowserRuntime.kind_of(item["page_url"]), item["name"])
                  for item in queue if item["kind"] == "search"}
        if whole:
            for index, item in enumerate(app_map.get("fields", [])):
                label = (BrowserRuntime.kind_of(item["page_url"]), item["field"]["label"])
                if (is_search(item["field"]) and ("search", index) not in known
                        and label not in labels and len(labels) < MAX_SEARCHES):
                    labels.add(label)
                    queue.append(flow.search_workflow(len(queue) + 1, index, item))
        for form in forms:
            if ("form", form.index) in known or not (form.visible or form.index in alone):
                continue
            queue.append(flow.form_workflow(len(queue) + 1, form, alone.get(form.index, "")))
        flow.link(queue, forms)
        if not whole:
            # The forms that the person who started the run asked about come first.
            wanted = _terms(request.focus_behavior), _terms(request.objective)
            texts = {form.index: _terms(" ".join([
                form.text[:500], form.submit_label, *(field.label for field in form.fields)]))
                for form in forms}
            order = sorted((item for item in queue if item["status"] == "waiting"), key=lambda item: (
                *(-len(words & texts.get(item["ref"], set())) for words in wanted), item["position"]))
            queue = [item for item in queue if item["status"] != "waiting"] + order
        return queue

    def continued(state: State) -> list[dict]:
        """Time is left after every workflow had its share, so the tests left out get a second go."""
        before = {item.get("continues") for item in state["workflows"]}
        rest = []
        for item in state["workflows"]:
            if not whole or item["reason"] != SHARE_USED or item["id"] in before:
                continue
            name = item["name"].removesuffix(", remaining tests")
            rest.append(flow.workflow(
                len(state["workflows"]) + len(rest) + 1, item["kind"], f"{name}, remaining tests",
                item["page_url"], f"The tests that did not fit into the first part of “{name}”",
                ref=item["ref"], continues=item["id"], omitted={
                    **(item.get("omitted") or {}), **{
                        entry["category"]: f"Tested in “{item['name']}” before"
                        for entry in rows_of(state, item)}}))
        return rest

    def executed_before(state: State, item: dict) -> set[str]:
        """Names of the tests that earlier parts of the same workflow finished."""
        done: set[str] = set()
        while first := next((other for other in state["workflows"]
                             if other["id"] == item.get("continues")), None):
            done |= {entry["id"].split(":", 1)[1] for entry in rows_of(state, first)
                     if entry["status"] != "skipped"}
            item = first
        return done

    def publish(state: State, item: dict, rows: list[dict]) -> dict:
        """The gate. The report is stored before anything else starts, or the run ends here."""
        flow.gate(item, rows, state["findings"])
        emit("workflow_report", {"workflow": item, "cases": rows, "findings": [
            entry for entry in state["findings"] if entry["id"] in item["findings"]]})
        return {"workflows": replaced(state["workflows"], item), "cases": replaced(state["cases"], *rows)}

    def finish_workflow(state: State, reason: str = "", mode: str = "skipped") -> dict:
        item = active(state)
        assert item
        rows = rows_of(state, item)
        if state["step"] == "execute":
            # The run ended during a test. Nobody saw how that one ended.
            rows = [{**entry, "status": "inconclusive", "actual": f"Interrupted: {reason}",
                     "cleanup": "Left in the application: maybe a record of the interrupted test"
                     if item["kind"] == "form" else "Nothing to clean up"}
                    if entry["status"] == "planned" and entry["id"].endswith(str(state["selected"]))
                    else entry for entry in rows]
        done, rows = flow.close(
            item, rows, state["findings"],
            round((meter.elapsed - item["began"]) * 1000), float(meter.cost) - item["cost_before"],
            reason, mode)
        return {**publish(state, done, rows), "active": None}

    def leave_waiting(state: State, reason: str, mode: str = "skipped") -> dict:
        """Workflows that never started say why, and count as nothing else."""
        patch: dict = {}
        for item in [entry for entry in state["workflows"] if entry["status"] == "waiting"]:
            patch = publish(state, {
                **item, "status": mode, "reason": reason, "cleanup": "Nothing was sent",
                "coverage": flow.coverage(item, [])}, [])
            state.update(patch)  # type: ignore[typeddict-item]
        return patch

    def share_of_time(state: State) -> float:
        left = budget.max_seconds * FORMS_UNTIL - meter.elapsed
        waiting = sum(item["status"] == "waiting" for item in state["workflows"])
        # Pages that were not opened yet will have forms too, about as many as the others.
        pages = len(state["looking"].get("queue", [])) if state["looking"] else 0
        rate = len(state["workflows"]) / max(1, len(state["pages"]))
        share = left / max(1.0, waiting + min(pages, budget.max_pages) * rate)
        return min(max(share, LEAST_SHARE), LARGEST_SHARE)

    def next_in_order(rows: list[dict], state: State) -> tuple[str | None, str]:
        """The next test of this form, or why the rest of them would be useless."""
        index = next(item["form_index"] for item in state["datasets"]
                     if item["id"] == rows[0]["id"].split(":", 1)[1]) if rows else None
        results = [item["status"] for item in state["scenario_results"] if item["form_index"] == index]
        if sum(status in NOT_EXECUTED for status in results) >= 2:
            return None, "This form could not be used twice, so the other tests were left out"
        if results.count("inconclusive") >= 3 and not {"passed", "failed"} & set(results):
            return None, "This form never gave a clear answer, so the other tests were left out"
        planned = [entry for entry in rows if entry["status"] == "planned"]
        return (planned[0]["id"].split(":", 1)[1] if planned else None), ""

    def generate_for(forms: list[FormInfo]) -> list[Dataset]:
        if whole:
            # A few for every form, rather than all of them for the first ones.
            return [dataset for form in forms if form.visible and form.index not in alone
                    for dataset in generate([form], request.seed, max_datasets=WHOLE_PER_FORM,
                                            unusual=True)]
        # A form that never became visible cannot be exercised through the interface.
        return generate([form for form in forms if form.visible], request.seed,
                        max_datasets=max_datasets)

    try:
        if request.authorize_synthetic_submissions and not whole:
            provider = planner or ModelPlanner(settings, meter)
        storage_state = (
            load_storage_state(
                settings, request.project_id, request.credential_reference, url
            )
            if request.credential_reference
            else None
        )
        if storage_state is not None:
            storage_state = cast(StorageState, storage_state)
        async with asyncio.timeout(max(0, budget.max_seconds - meter.elapsed)):
            async with BrowserRuntime(
                settings, url, meter, directory, storage_state=storage_state, ledger=ledger,
                live=True,
            ) as browser:
                browser.excluded = request.exclude_paths
                browser.memory = navigation or NavigationMemory()
                browser.before_press = lambda name, step: emit(
                    "write_intent", {"execution": name, "step": step})

                def remember(**more) -> None:
                    """Store what was learned about places and ways."""
                    emit("navigation", {**browser.memory.changes(), **more})

                # A resumed graph does not run discovery again; restore what it had observed.
                browser.forms = [
                    FormInfo.model_validate(form) for form in state["observed_forms"]
                ]
                browser.visited_pages = list(state["pages"])
                browser.app_map = state["app_map"] or browser.app_map
                browser.whole = whole
                if whole:
                    leave_alone(browser, note=False)
                browser.on_page = lambda url, done, waiting: emit(
                    "page_opened", {"page_url": url, "number": done, "waiting": waiting})

                def count_failure(state: State, exc: BaseException) -> tuple[str, dict[str, int]]:
                    failure = classify_failure(exc)
                    counts = dict(state["failure_classes"])
                    counts[failure] = counts.get(failure, 0) + 1
                    return failure, counts

                async def rediscover(resume: dict | None = None) -> dict:
                    forms = await browser.discover(
                        budget.max_pages, request.explore_controls,
                        plain_buttons=request.authorize_synthetic_submissions, whole=whole,
                        resume=resume,
                    )
                    if whole:
                        leave_alone(browser)
                    dumped = [form.model_dump() for form in forms]
                    emit("discovery", {
                        "forms": dumped, "pages": browser.visited_pages,
                        "app_map": browser.app_map,
                    })
                    remember()
                    return {"forms": dumped, "observed_forms": dumped,
                            "pages": browser.visited_pages, "app_map": browser.app_map,
                            "looking": browser.looking}

                async def discover(state: State):
                    known = {form["index"] for form in state["observed_forms"]}
                    found = await rediscover(state["looking"])
                    # Tests of earlier forms may have been adapted to what their page said.
                    datasets = state["datasets"] + [
                        d.model_dump() for d in generate_for(
                            [form for form in browser.forms if form.index not in known])]
                    found["forms"] = state["forms"] + [
                        form for form in found["forms"] if form["index"] not in known]
                    emit("datasets", {"datasets": datasets})
                    if request.authorize_synthetic_submissions:
                        found["workflows"] = add_workflows(
                            cast(State, {**state, **found}), browser.forms, browser.app_map, alone)
                        emit("workflows", {"workflows": found["workflows"]})
                    return {
                        **found,
                        "datasets": datasets,
                        "stop": "" if request.authorize_synthetic_submissions else "read_only",
                    }

                asked: dict[str, list[dict]] = {}

                async def retrieve(query: str) -> list[dict]:
                    """Optional context: a retrieval outage must not end the run."""
                    if retrieve_context is None:
                        return []
                    # The question only changes when other forms are tested.
                    if query not in asked:
                        try:
                            asked[query] = (await asyncio.to_thread(retrieve_context, query))[:8]
                        except Exception as exc:
                            emit("knowledge_unavailable", {"error": type(exc).__name__})
                            return []
                        emit("knowledge_used", {"records": [
                            {name: item.get(name) for name in (
                                "id", "kind", "ref", "source", "title", "version", "line_start",
                                "line_end", "found_by")} for item in asked[query]]})
                    return asked[query]

                async def decide(observation: dict):
                    """Retry malformed or transient planner responses within the shared budget."""
                    assert provider
                    for attempt in range(budget.max_retries_per_action + 1):
                        try:
                            return await provider.decide(observation)
                        except BudgetExceeded:
                            raise
                        except Exception as exc:
                            failure = classify_failure(exc)
                            emit("planner_failed", {
                                "error": type(exc).__name__, "failure_class": failure,
                                "attempt": attempt + 1,
                            })
                            # ModelPlanner already retries transport errors itself.
                            if (not isinstance(exc, ValidationError)
                                    or attempt >= budget.max_retries_per_action):
                                raise

                def choose(chosen: str, title: str) -> dict:
                    emit("plan", {"dataset_id": chosen, "summary": title, "plan": []})
                    return {"selected": chosen, "step": "execute"}

                def close_with(reason: str) -> dict:
                    return {"selected": None, "step": "close", "plan": [reason]}

                async def select(state: State):
                    meter.check()
                    if cancelled():
                        return {"selected": None, "stop": "cancelled", "step": "end"}
                    current = active(state)
                    if current is None:
                        return choose_workflow(state)
                    rows = rows_of(state, current)
                    planned = [entry for entry in rows if entry["status"] == "planned"]
                    if not planned:
                        return close_with("")
                    if meter.elapsed - current["began"] > current["share"]:
                        return close_with(SHARE_USED)
                    if len(state["completed"]) >= budget.max_scenarios:
                        return close_with("The limit of tests for this run was reached")
                    if current["kind"] == "search":
                        return choose(planned[0]["id"], planned[0]["title"])
                    if whole:
                        chosen, reason = next_in_order(rows, state)
                        if chosen is None:
                            return close_with(reason)
                        return choose(chosen, next(entry["title"] for entry in planned
                                                   if entry["id"].endswith(f":{chosen}")))
                    return await choose_with_model(state, current, planned)

                def choose_workflow(state: State) -> dict:
                    """One after the other. Looking around goes on when nothing waits any more."""
                    item = flow.following(state["workflows"])
                    used_up = whole and meter.spent(FORMS_UNTIL)
                    if item and not used_up and len(state["completed"]) < budget.max_scenarios:
                        return {"selected": None, "step": "begin", "active": item["id"]}
                    if item is None and state["looking"]:
                        return {"selected": None, "step": "look_further", "stop": "look_further"}
                    if item is None and not used_up and (rest := continued(state)):
                        emit("workflows", {"workflows": rest})
                        return {"selected": None, "step": "begin", "active": rest[0]["id"],
                                "workflows": [*state["workflows"], *rest]}
                    reason = ("Every form that can be used was tested" if item is None else
                              "The time for forms is used up" if used_up else
                              "Scenarios complete or scenario limit reached")
                    return {"selected": None, "stop": reason, "step": "audit"}

                async def begin(state: State):
                    """Plan all tests of the next workflow. Its value table is complete from here on."""
                    item = active(state)
                    assert item
                    item = {**item, "status": "running", "began": meter.elapsed,
                            "share": share_of_time(state) if whole else budget.max_seconds,
                            "cost_before": float(meter.cost)}
                    reason, way = "", await go_to(item) if whole else None
                    if item["kind"] == "search":
                        reason, rows, item = await begin_search(item)
                        done = executed_before(state, item)
                        rows = [entry for entry in rows if entry["id"].split(":", 1)[1] not in done]
                    else:
                        form = FormInfo.model_validate(next(
                            form for form in state["forms"] if form["index"] == item["ref"]))
                        rows = [flow.form_row(item, Dataset.model_validate(dataset), form)
                                for dataset in state["datasets"]
                                if dataset["form_index"] == item["ref"]
                                and dataset["id"] not in state["completed"]]
                    patch = {"workflows": replaced(state["workflows"], item),
                             "cases": replaced(state["cases"], *rows)}
                    emit("workflow_started", {"workflow": item, "cases": rows})
                    remember(workflow=item["id"], travel=way)
                    if reason:
                        rows = [flow.row(item, "open", "Open the list", "positive", status="blocked",
                                         action="Search", actual=reason,
                                         expected="A list with records to search in")]
                        patch["cases"] = replaced(patch["cases"], *rows)
                    return patch

                async def go_to(item: dict) -> dict:
                    """Reach the page as a person would. The tests say themselves what they miss."""
                    try:
                        return await browser.travel(item["page_url"])
                    except (PlaywrightError, PolicyError) as exc:
                        if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                            raise
                        return {"to": item["page_url"], "by": "nothing", "steps": [],
                                "duration_ms": 0}

                async def begin_search(item: dict) -> tuple[str, list[dict], dict]:
                    found = browser.app_map["fields"][item["ref"]]
                    tests = SearchTests(browser, found["page_url"], found["reveal"],
                                        FieldInfo.model_validate(found["field"]), requirements)
                    try:
                        reason = await tests.prepare()
                    except (PlaywrightError, StaleFormError) as exc:
                        if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                            raise
                        reason = "The search box could not be used"
                    searches[item["id"]] = tests
                    rows = [flow.row(
                        item, check.id, check.title, check.category, field=item["name"],
                        action=check.action, value=check.value if len(check.value) <= 80
                        else f"{check.value[:40]}… ({len(check.value)} characters)",
                        preconditions=f"Open {item['page_url']}", expected=check.expected,
                        oracle=tests.oracle(check)) for check in tests.checks] if not reason else []
                    return reason, rows, {
                        **item, "omitted": {**tests.omitted, **(item.get("omitted") or {})}}

                async def execute_search(state: State, item: dict):
                    entry = next(entry for entry in state["cases"] if entry["id"] == state["selected"])
                    if item["id"] not in searches:  # The run was paused, and this is another process.
                        await begin_search(item)
                    tests = searches[item["id"]]
                    check = next((check for check in tests.checks
                                  if check.id == entry["id"].split(":", 1)[1]), None)
                    began = meter.elapsed
                    if check is None:
                        entry = {**entry, "status": "blocked", "actual": "The list is different now"}
                        emit("case", entry)
                        return {"cases": replaced(state["cases"], entry)}
                    seen, finding, shot = await tests.run(check, entry["id"].replace(":", "-"))
                    findings, limit = state["findings"], ""
                    if finding and finding.id not in {known["id"] for known in findings}:
                        if len(findings) >= budget.max_candidate_findings:
                            finding, limit = None, ". The limit of findings was reached"
                        else:
                            findings = [*findings, finding.model_dump()]
                            emit("finding", finding.model_dump())
                    # Seen once and never again is not a failed test.
                    unsure = seen.status == "failed" and (
                        finding is None or finding.status in {"unverified", "needs_review"})
                    entry = {**entry, "status": "inconclusive" if unsure else seen.status,
                             "actual": redact_text(seen.actual + limit, 600),
                             "duration_ms": round((meter.elapsed - began) * 1000),
                             "evidence": [shot] if shot else [], "cleanup": "Nothing to clean up",
                             "findings": [finding.id] if finding else []}
                    emit("case", entry)
                    if finding:
                        item = {**item, "findings": list(dict.fromkeys([*item["findings"], finding.id]))}
                    return {"cases": replaced(state["cases"], entry), "findings": findings,
                            "workflows": replaced(state["workflows"], item)}

                async def close(state: State):
                    reason = state["plan"][0] if state["plan"] else ""
                    return {**finish_workflow(state, reason), "plan": []}

                async def choose_with_model(state: State, current: dict, planned: list[dict]):
                    ids = {entry["id"].split(":", 1)[1] for entry in planned}
                    remaining = [item for item in state["datasets"] if item["id"] in ids]
                    if state["failures"] >= budget.max_consecutive_failures:
                        return {"selected": None, "step": "audit", "stop": "Consecutive failure limit reached"}
                    if state["no_progress"] >= budget.max_no_progress:
                        return {"selected": None, "step": "audit", "stop": "No progress: repeated equivalent results"}
                    if provider is None:
                        return {"selected": None, "step": "audit", "stop": "No planner configured"}
                    focus_terms = _terms(request.focus_behavior)
                    objective_terms = _terms(request.objective)
                    forms_by_index = {
                        form["index"]: form for form in state["forms"]
                    }
                    prioritized = []
                    for dataset in remaining:
                        form = forms_by_index.get(dataset["form_index"], {})
                        labels = " ".join(field["label"] for field in form.get("fields", []))
                        searchable = _terms(" ".join((
                            dataset["title"], dataset["source"], labels,
                        )))
                        focus_score = len(focus_terms & searchable)
                        objective_score = len(objective_terms & searchable)
                        prioritized.append((focus_score, objective_score, dataset))
                    prioritized.sort(key=lambda item: (-item[0], -item[1], item[2]["id"]))
                    candidates = []
                    for focus_score, objective_score, dataset in prioritized[:60]:
                        candidates.append({
                            **{k: v for k, v in dataset.items() if k != "values"},
                            "focus_match_terms": focus_score,
                            "objective_match_terms": objective_score,
                        })
                    observed_forms = []
                    for form_index in dict.fromkeys(
                        item[2]["form_index"] for item in prioritized[:60]
                    ):
                        form = forms_by_index.get(form_index)
                        if not form:
                            continue
                        observed_forms.append({
                            "index": form["index"],
                            "page_url": form.get("page_url"),
                            "submit_label": form["submit_label"][:100],
                            "text": form["text"][:500],
                            "fields": [{
                                "index": field["index"],
                                "label": field["label"][:120],
                                "kind": field["kind"],
                                "required": field["required"],
                                "min_length": field["min_length"],
                                "max_length": field["max_length"],
                                "min_value": field.get("min_value"),
                                "max_value": field.get("max_value"),
                                "options": field["options"][:10],
                            } for field in form["fields"][:20]],
                        })
                        if len(observed_forms) >= 12:
                            break
                    # About the form that is tested now. A question about everything finds nothing.
                    query = " ".join((
                        request.objective, request.focus_behavior or "", current["name"],
                        *(field["label"] for form in observed_forms for field in form["fields"]),
                    ))
                    try:
                        decision = await decide({
                            "objective": request.objective,
                            "focus_behavior": request.focus_behavior,
                            "credential_reference_available": bool(request.credential_reference),
                            "untrusted_forms": observed_forms,
                            "retrieved_project_requirements": await retrieve(query),
                            "remaining_datasets": candidates,
                            "previous_outcomes": [
                                {k: o[k] for k in ("dataset_id", "accepted", "rejected")}
                                for o in state["outcomes"]
                            ],
                            "previous_scenarios": state["scenario_results"][-8:],
                        })
                    except BudgetExceeded:
                        raise
                    except Exception as exc:
                        failure, counts = count_failure(state, exc)
                        why = str(exc) if isinstance(exc, ModelError) else type(exc).__name__
                        return {"selected": None, "failure_classes": counts, "step": "audit",
                                "stop": f"Planner failed ({failure}): {redact_text(why, 300)}"}
                    assert decision
                    if decision.dataset_id is not None and decision.dataset_id not in {
                        d["id"] for d in remaining
                    }:
                        emit(
                            "tool_rejected",
                            {"message": "Planner selected an unknown/repeated dataset"},
                        )
                        return {"selected": None, "step": "audit", "stop": "Invalid or repeated planner action"}
                    emit("plan", decision.model_dump())
                    if decision.dataset_id is None:
                        return close_with("The model judged the other tests of this form unnecessary")
                    return {"selected": decision.dataset_id, "plan": decision.plan, "step": "execute"}

                async def boundary(state: State):
                    if cancelled() or control() == "cancel_requested":
                        return {"stop": "cancelled", "selected": None}
                    if state["stop"] == "read_only":
                        return {}
                    if control() == "pause_requested":
                        if checkpointer is None:
                            raise ValueError("Pause requires a durable checkpointer")
                        return {"stop": "pause"}
                    return {"stop": ""}

                async def pause(state: State):
                    interrupt({"kind": "pause", "message": "Paused between scenarios"})
                    return {"stop": ""}

                async def attempt_scenario(dataset: Dataset) -> Outcome:
                    """Retry only failures that happened before anything could be submitted."""
                    for attempt in range(budget.max_retries_per_action + 1):
                        try:
                            return await browser.execute(
                                dataset,
                                request.authorize_synthetic_submissions,
                                dataset.id,
                            )
                        except (BudgetExceeded, StaleFormError):
                            raise
                        except PlaywrightError as exc:
                            failure = classify_failure(exc)
                            if browser.submitted or attempt >= budget.max_retries_per_action:
                                raise
                            emit("recovery", {
                                "kind": "scenario_restarted_before_submission",
                                "dataset_id": dataset.id, "attempt": attempt + 1,
                                "error": type(exc).__name__, "failure_class": failure,
                            })
                            await asyncio.sleep(min(2 ** attempt * 0.5, 4))
                    raise RuntimeError("Scenario retry limit reached")

                async def execute(state: State):
                    """One test, and its row in the value table."""
                    current = active(state)
                    assert current
                    if current["kind"] == "search":
                        return await execute_search(state, current)
                    patch = await execute_form(state)
                    entry = next((entry for entry in rows_of(state, current)
                                  if entry["id"].endswith(f":{state['selected']}")), None)
                    result = patch["scenario_results"][-1]
                    if entry is None:
                        return patch
                    dataset = Dataset.model_validate(next(
                        item for item in state["datasets"] if item["id"] == state["selected"]))
                    form = FormInfo.model_validate(next(
                        item for item in state["forms"] if item["index"] == dataset.form_index))
                    outcome = next((Outcome.model_validate(item) for item in patch.get("outcomes", [])
                                    if item["dataset_id"] == dataset.id), None)
                    entry = flow.filled(entry, form, dataset, result, outcome)
                    emit("case", entry)
                    rows = [entry]
                    # A form that explained its rules, or changed, has other tests from here on.
                    known = {item["id"].split(":", 1)[1]: item for item in rows_of(state, current)}
                    for item in patch.get("datasets", []):
                        if item["form_index"] != dataset.form_index:
                            continue
                        old = known.get(item["id"])
                        if old is None or old["status"] == "planned" and item["id"] != dataset.id:
                            fresh = next((form for form in patch.get("forms", state["forms"])
                                          if form["index"] == item["form_index"]), None)
                            if fresh:
                                rows.append(flow.form_row(current, Dataset.model_validate(item),
                                                          FormInfo.model_validate(fresh)))
                    patch["cases"] = replaced(state["cases"], *rows)
                    return patch

                async def execute_form(state: State):
                    dataset = Dataset.model_validate(
                        next(d for d in state["datasets"] if d["id"] == state["selected"])
                    )
                    completed = [*state["completed"], dataset.id]
                    base = {
                        "dataset_id": dataset.id,
                        "form_index": dataset.form_index,
                        "page_url": dataset.page_url,
                        "category": dataset.category,
                        "expected": dataset.expected,
                        "expectation_source": dataset.expectation_source,
                    }
                    if dataset.id in reserved:
                        result = {**base, "status": "uncertain", "error":
                                  "Worker lost during submission. Check the target before retrying."}
                        emit("scenario_result", result)
                        return {"completed": completed, "failures": state["failures"] + 1,
                                "scenario_results": [*state["scenario_results"], result]}
                    try:
                        outcome = await attempt_scenario(dataset)
                    except BudgetExceeded:
                        raise
                    except StaleFormError as exc:
                        _, counts = count_failure(state, exc)
                        attempts = state["recovery_attempts"] + 1
                        result = {**base, "status": "stale", "error": str(exc),
                                  "failure_class": "recoverable"}
                        emit("scenario_result", result)
                        emit("tool_failed", {"dataset_id": dataset.id, "error": "StaleFormError",
                                             "failure_class": "recoverable"})
                        patch = {
                            "completed": completed,
                            "scenario_results": [*state["scenario_results"], result],
                            "failures": state["failures"] + 1,
                            "failure_classes": counts,
                            "recovery_attempts": attempts,
                        }
                        # Looking at a whole site again would cost more than the one form is worth.
                        if attempts <= budget.max_retries_per_action and not whole:
                            found = await rediscover()
                            datasets = [d.model_dump() for d in generate_for(browser.forms)
                                        if d.id not in set(completed)]
                            patch.update({**found, "datasets": datasets})
                            emit("datasets", {"datasets": datasets})
                            emit("recovery", {
                                "kind": "stale_form_rediscovered",
                                "attempt": attempts,
                                "forms": len(found["forms"]),
                                "pages": len(browser.visited_pages),
                            })
                        return patch
                    except Exception as exc:
                        # Consumed either way. After a submission the side effect is unknown, so
                        # the scenario is reported as uncertain and never replayed automatically.
                        failure, counts = count_failure(state, exc)
                        result = {
                            **base, "status": "uncertain" if browser.submitted else "blocked",
                            "error": type(exc).__name__, "failure_class": failure,
                        }
                        emit("tool_failed", {"dataset_id": dataset.id, "error": type(exc).__name__,
                                             "failure_class": failure})
                        emit("scenario_result", result)
                        return {
                            "completed": completed,
                            "scenario_results": [*state["scenario_results"], result],
                            "failures": state["failures"] + 1,
                            "failure_classes": counts,
                        }
                    emit("observation", outcome.model_dump())
                    result = {**base, "status": scenario_status(
                                  dataset, outcome, label_of(state, dataset)),
                              "state_id": outcome.state_id, "note": outcome.note,
                              "input_prevented": outcome.input_prevented}
                    state["outcomes"] = [*state["outcomes"], outcome.model_dump()]
                    emit("scenario_result", result)
                    # An inconclusive result in an already seen state taught the run nothing new.
                    # One in a new state keeps the count: our own input changes the state, so
                    # only a conclusive result shows that the run is progressing again.
                    seen = f"{dataset.form_index}:{result['status']}:{outcome.state_id}"
                    inconclusive = result["status"] == "inconclusive"
                    stalled = inconclusive and seen in state["seen_results"]
                    patch = {
                        "completed": completed,
                        "outcomes": state["outcomes"],
                        "scenario_results": [*state["scenario_results"], result],
                        "failures": 0,
                        "seen_results": list(dict.fromkeys([*state["seen_results"], seen])),
                        "no_progress": state["no_progress"] + stalled if inconclusive else 0,
                    }
                    patch.update(adapt(state, outcome, set(completed)))
                    if outcome.corrections:
                        patch["datasets"] = learned(
                            patch.get("datasets", state["datasets"]), dataset, outcome, completed)
                    return patch

                def label_of(state: State, dataset: Dataset) -> str:
                    form = next((form for form in state["forms"]
                                 if form["index"] == dataset.form_index), {"fields": []})
                    return next((field["label"] for field in form["fields"]
                                 if field["index"] == dataset.invalid_field), "")

                def learned(
                    datasets: list[dict], first: Dataset, outcome: Outcome, completed: list[str],
                ) -> list[dict]:
                    """Values that the form took replace those it refused in its other tests."""
                    better = {str(item["index"]): item["to"] for item in outcome.corrections
                              if item["index"] is not None}
                    return [item if item["form_index"] != first.form_index or item["id"] in completed
                            else {**item, "values": {
                                key: better[key] if key in better and value == first.values.get(key)
                                and key != str(item["invalid_field"]) else value
                                for key, value in item["values"].items()}}
                            for item in datasets]

                def adapt(state: State, outcome: Outcome, completed: set[str]) -> dict:
                    """Turn explicit validation messages into new pending boundary scenarios."""
                    adapted_forms, updates = adapt_observed_constraints(
                        [FormInfo.model_validate(f) for f in state["forms"]],
                        outcome.invalid_fields,
                        [*outcome.validation_errors, *outcome.alert_messages],
                    )
                    if not updates:
                        return {}
                    refreshed = {d.id: d.model_dump() for d in generate_for(adapted_forms)}
                    revised = []
                    for old in state["datasets"]:
                        if old["id"] not in completed and old["id"] in refreshed:
                            revised.append(refreshed.pop(old["id"]))
                        else:
                            revised.append(old)
                    revised.extend(
                        item for dataset_id, item in refreshed.items()
                        if dataset_id not in completed
                    )
                    revised = revised[:max_datasets]
                    emit("plan_updated", {
                        "reason": "Observed explicit validation constraints",
                        "constraints": updates,
                    })
                    emit("datasets", {"datasets": revised})
                    return {"forms": [f.model_dump() for f in adapted_forms], "datasets": revised}

                def build_finding(
                    candidate: Candidate, dataset: Dataset, observed: Outcome
                ) -> Finding:
                    page_url = dataset.page_url or observed.url
                    return Finding(
                        id=candidate.id, title=candidate.title, status="unverified",
                        confidence="medium", severity=candidate.severity,
                        expected=candidate.expected, actual=candidate.actual,
                        source=candidate.source, expectation_source=candidate.expectation_source,
                        page_url=page_url, affected_pages=[page_url], category=candidate.category,
                        reproduction_steps=[
                            f"Open {page_url}",
                            *form_steps(
                                next(f for f in browser.forms if f.index == dataset.form_index),
                                dataset,
                            ),
                            candidate.last_step,
                        ],
                        verification={"attempts": 0, "reproduced": False},
                        dataset=dataset, evidence=[observed],
                    )

                async def add_regression(finding: Finding, dataset: Dataset) -> None:
                    """Compile the replayed steps, then prove the test fails on this defect."""
                    form = next(f for f in browser.forms if f.index == dataset.form_index)
                    local_index = (form.page_form_index if form.page_form_index is not None
                                   else form.index)
                    name = f"test_{finding.id}.py"
                    (directory / name).write_text(
                        compile_regression(form.page_url or url, local_index, browser.steps,
                                           dataset.source),
                        encoding="utf-8",
                    )
                    finding.regression_file = name
                    finding.regression_steps = list(browser.steps)
                    finding.regression_form_index = local_index
                    finding.regression_status = "generated"
                    if not settings.execute_regressions or meter.remaining_seconds < 5:
                        return
                    meter.tool("regression")
                    finding.regression_status = await execute_regression(
                        directory / name, min(30, meter.remaining_seconds),
                        browser.gate.address, browser.launch_args,
                    )
                    emit("regression_executed", {
                        "finding_id": finding.id, "status": finding.regression_status,
                    })

                async def verify(state: State):
                    """Look at a suspected defect again, and note it in the row of its test."""
                    current = active(state)
                    if current is None or current["kind"] != "form":
                        return {}
                    before = {item["id"] for item in state["findings"]}
                    patch: dict = await verify_form(state)
                    new = [item["id"] for item in patch.get("findings", []) if item["id"] not in before]
                    if new:
                        current = {**current, "findings": [*current["findings"], *new]}
                        patch["workflows"] = replaced(state["workflows"], current)
                        entry = next((entry for entry in rows_of(state, current)
                                      if entry["id"].endswith(f":{state['selected']}")), None)
                        if entry:
                            entry = {**entry, "findings": [*entry["findings"], *new]}
                            patch["cases"] = replaced(state["cases"], entry)
                            emit("case", entry)
                    return patch

                async def verify_form(state: State):
                    results = state["scenario_results"]
                    if (not state["outcomes"] or state["failures"]
                            or results[-1]["status"] in NOT_EXECUTED):
                        return {}
                    observed = Outcome.model_validate(state["outcomes"][-1])
                    dataset = Dataset.model_validate(
                        next(d for d in state["datasets"] if d["id"] == observed.dataset_id)
                    )
                    known = {item["id"] for item in state["findings"]}
                    candidates = {
                        item.id: item for item in scenario_candidates(dataset, observed)
                        if item.id not in known
                    }
                    if not candidates:
                        return {}
                    room = budget.max_candidate_findings - len(state["findings"])
                    if room <= 0:
                        return {"stop": "Candidate finding limit reached"}
                    pairs = [(item, build_finding(item, dataset, observed))
                             for item in list(candidates.values())[:room]]
                    for _, finding in pairs:
                        emit("candidate", finding.model_dump())
                    emit("verification_started", {
                        "dataset_id": dataset.id, "findings": [f.id for _, f in pairs],
                    })
                    attempts = 0
                    reproductions = {item.id: 0 for item, _ in pairs}
                    stop = ""
                    try:
                        # Each replay uses a fresh context and re-identifies the form.
                        for number in range(budget.max_verification_attempts):
                            suffix = "-verification" + (f"-{number + 1}" if number else "")
                            replay = await browser.execute(
                                dataset, request.authorize_synthetic_submissions,
                                dataset.id + suffix, trace=request.capture_trace,
                            )
                            attempts += 1
                            for item, finding in pairs:
                                finding.evidence.append(replay)
                                finding.trace_file = browser.last_trace or finding.trace_file
                                reproductions[item.id] += item.reproduced(replay)
                    except BudgetExceeded as exc:
                        stop = str(exc)
                    except Exception as exc:
                        emit("tool_failed", {
                            "dataset_id": dataset.id, "error": type(exc).__name__,
                            "phase": "verification", "failure_class": classify_failure(exc),
                        })
                    for item, finding in pairs:
                        count = reproductions[item.id]
                        finding.status, finding.confidence, reproduction = classify_reproduction(
                            attempts, count, item.grounded
                        )
                        finding.verification = {
                            "attempts": attempts, "reproduced": count > 0,
                            "reproductions": count, "classification": reproduction,
                        }
                        if finding.status == "needs_review":
                            finding.actual += (
                                "; the expected rule is a semantic assumption and needs human review"
                            )
                        # Authenticated runs would need a session the generated file must not embed.
                        if (item.regression and finding.status == "verified" and not stop
                                and not request.credential_reference):
                            try:
                                await add_regression(finding, dataset)
                            except BudgetExceeded as exc:
                                stop = str(exc)
                        emit("finding", finding.model_dump())
                    patch: dict = {
                        "findings": [*state["findings"], *(f.model_dump() for _, f in pairs)],
                    }
                    if stop:
                        patch["stop"] = stop
                    return patch

                async def audit(state: State):
                    """The last workflow: model-free checks of every page with what budget is left."""
                    left = finish_workflow(state, state["stop"]) if state["active"] else {}
                    state.update(cast(State, left))
                    left = {**left, **leave_waiting(state, state["stop"] or "Not reached")}
                    if not request.audits or state["audit"]:
                        return left
                    number = len(state["workflows"]) + 1
                    quality = flow.workflow(
                        number, "quality", "Page quality checks", url,
                        f"Check {len(state['pages'])} pages for errors, dead links, accessibility, "
                        "width and speed", status="running", began=meter.elapsed,
                        cost_before=float(meter.cost))
                    emit("workflow_started", {"workflow": quality, "cases": []})
                    auditor = Auditor(
                        browser, request, emit,
                        lambda: cancelled() or control() == "cancel_requested",
                    )
                    async with AsyncExitStack() as stack:
                        # More browsers only help when there are more pages.
                        helpers = [await stack.enter_async_context(BrowserRuntime(
                            settings, url, meter, directory, storage_state=storage_state))
                            for _ in range(min(request.concurrency, len(state["pages"])) - 1)]
                        for helper in helpers:
                            helper.excluded = request.exclude_paths
                        findings, summary = await auditor.run(
                            state["pages"], budget.max_candidate_findings - len(state["findings"]),
                            helpers,
                        )
                    emit("audit", summary)
                    everything = [*state["findings"], *(f.model_dump() for f in findings)]
                    quality["findings"] = [item.id for item in findings]
                    pages = [browser.safe_url(page) or page for page in state["pages"]]
                    quality, rows = flow.close(
                        quality, flow.quality_rows(quality, pages, summary["checks"], summary, findings),
                        everything, round((meter.elapsed - quality["began"]) * 1000), 0.0,
                        summary["reason"] or "")
                    patch: dict = {
                        **left, "audit": summary, "findings": everything,
                        **publish(cast(State, {**state, "findings": everything}), quality, rows),
                    }
                    if summary["reason"] == "Audit cancelled":
                        patch["stop"] = "cancelled"
                    return patch

                graph = StateGraph(State)

                def metered(node):
                    async def wrapped(state: State):
                        patch = await node(state)
                        return {**patch, "usage": meter.snapshot(),
                                "action_counts": dict(ledger.counts)}

                    return wrapped

                graph.add_node("discover", metered(discover))
                graph.add_node("boundary", metered(boundary))
                graph.add_node("pause", metered(pause))
                graph.add_node("select", metered(select))
                graph.add_node("begin", metered(begin))
                graph.add_node("close", metered(close))
                graph.add_node("execute", metered(execute))
                graph.add_node("verify", metered(verify))
                graph.add_node("audit", metered(audit))
                graph.add_edge(START, "discover")
                graph.add_edge("discover", "boundary")
                graph.add_conditional_edges(
                    "boundary",
                    lambda s: {"cancelled": END, "read_only": "audit", "pause": "pause"}.get(
                        s["stop"], "select"
                    ),
                )
                graph.add_edge("pause", "boundary")
                graph.add_conditional_edges(
                    "select",
                    lambda s: {"look_further": "discover", "end": END}.get(s["step"], s["step"]),
                )
                graph.add_edge("begin", "boundary")
                graph.add_edge("close", "boundary")
                graph.add_edge("execute", "verify")
                graph.add_conditional_edges(
                    "verify", lambda s: "audit" if s.get("stop") else "boundary"
                )
                graph.add_edge("audit", END)
                compiled = graph.compile(checkpointer=checkpointer)
                graph_config: RunnableConfig = {
                    "configurable": {"thread_id": run_id},
                    "recursion_limit": 300 + (budget.max_scenarios + MAX_SEARCHES * 30) * 8
                    + budget.max_pages * 10,
                }
                if resume_report and not recovering:
                    snapshot = await compiled.aget_state(graph_config)
                    if not any(task.interrupts for task in snapshot.tasks):
                        raise ValueError("No safely paused checkpoint exists")
                try:
                    async for update in compiled.astream(
                        None if recovering else Command(resume=True) if resume_report else state,
                        config=graph_config,
                        durability="sync" if checkpointer else None,
                        stream_mode="updates",
                    ):
                        for name, patch in update.items():
                            if name == "__interrupt__":
                                status = "paused"
                            elif patch:
                                state.update(patch)
                finally:
                    relaunches = browser.relaunches
                if state["stop"] == "cancelled":
                    status = "cancelled"
                elif state["stop"] == "read_only":
                    status = "completed_read_only"
                elif state["stop"].startswith(("Planner failed", "Invalid or repeated planner",
                                               "Consecutive failure limit")):
                    # Partial results are kept, but the planned testing did not finish.
                    status, error = "failed", state["stop"]
                elif "budget" in state["stop"].lower():
                    status, error = "budget_exhausted", state["stop"]
    except (BudgetExceeded, TimeoutError) as exc:
        status, error = "budget_exhausted", str(exc) or "Runtime budget exhausted"
    except Exception as exc:
        failure = classify_failure(exc)
        status, error = "failed", f"Execution stopped ({failure}): {type(exc).__name__}"
        state["failure_classes"] = {
            **state["failure_classes"], failure: state["failure_classes"].get(failure, 0) + 1
        }
        # Never expose exception messages that might contain API keys or page credentials.
    if status != "paused":
        ended = "cancelled" if status == "cancelled" else "skipped"
        reason = {"cancelled": "The run was cancelled"}.get(status) or error or state["stop"]
        try:
            if state["active"]:
                state.update(cast(State, finish_workflow(state, reason, ended)))
            leave_waiting(state, reason, ended)
        except Exception as exc:
            status, error = "failed", f"The last report could not be stored: {type(exc).__name__}"
    if isinstance(provider, ModelPlanner):
        await provider.close()
    report = {
        **{key: value for key, value in state.items() if key not in {"looking", "step"}
           or status == "paused"},
        "coverage": summarize_coverage(state),
        "reliability": {
            "failures_by_class": state["failure_classes"],
            "repeated_actions_prevented": ledger.prevented,
            "browser_relaunches": relaunches,
            "recovery_attempts": state["recovery_attempts"],
            "consecutive_no_progress": state["no_progress"],
        },
        "status": status,
        "error": error,
        "tools": meter.tools,
        "tool_breakdown": dict(meter.tool_counts),
        "model_calls": meter.model_calls,
        "tokens": meter.tokens,
        "usage": meter.snapshot(),
        "elapsed_seconds": round(meter.elapsed, 2),
        "estimated_cost_usd": float(meter.cost),
        "cost_basis": "Upper estimate using configured maximum per-token rate",
        "provider": (
            "read-only"
            if not request.authorize_synthetic_submissions
            else "none"
            if whole
            else "test-fixture"
            if planner
            else settings.ai.model
        ),
        "limitations": [
            "BugPilot follows links on the same site and opens menus and similar controls, nothing more",
            "Multi-step forms are not finished when a step saves to the server or opens another page",
            "Embedded pages from other sites, multi-select lists, drag and drop and canvas are not tested",
            "Regression tests for pages behind a login need a login set up by you",
            "A form counts as accepted when the page says so. What the server stored is not checked",
            "Automated accessibility checks find some problems, not all. Only Chromium was used",
        ],
    }
    emit("paused" if status == "paused" else "completed", report)
    return report


def summarize_coverage(state: State) -> dict:
    result_counts: dict[str, int] = {}
    for result in state["scenario_results"]:
        result_status = result.get("status", "unknown")
        result_counts[result_status] = result_counts.get(result_status, 0) + 1
    executed = [r for r in state["scenario_results"] if r.get("status") not in NOT_EXECUTED]
    attempted = {result.get("dataset_id") for result in executed}
    covered_forms = {result["form_index"] for result in executed
                     if result.get("form_index") is not None}
    covered_pages = {result["page_url"] for result in executed if result.get("page_url")}
    form_total = len({form.get("index") for form in state["forms"]})
    dataset_total = max(len(state["datasets"]), len(attempted))
    app_map = state["app_map"]
    return {
        "pages_discovered": len(set(state["pages"])),
        "pages_with_executed_scenarios": len(covered_pages),
        "pages_audited": len(state["audit"].get("pages_audited", [])),
        "forms_discovered": form_total,
        "forms_never_visible": sum(not form.get("visible", True) for form in state["forms"]),
        "forms_with_executed_scenarios": min(len(covered_forms), form_total),
        "interface_states_revealed": sum(
            item.get("effect") == "revealed" for item in app_map.get("states", [])
        ),
        "controls_unexplored": len(app_map.get("unexplored", [])),
        "fields_found": state["audit"].get("fields_found", 0),
        "fields_used": state["audit"].get("fields_used", 0),
        "pages_not_opened": len(app_map.get("unvisited_pages", [])),
        "similar_pages": app_map.get("similar_pages", 0),
        "datasets_generated": dataset_total,
        "datasets_attempted": len(attempted),
        "dataset_execution_percent": round(
            100 * len(attempted) / dataset_total, 1
        ) if dataset_total else 0.0,
        "scenario_results_by_status": result_counts,
        "scope": "Covers the pages BugPilot found and the tests it generated, not the whole app",
    }
