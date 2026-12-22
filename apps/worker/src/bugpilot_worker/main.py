import asyncio
from contextlib import suppress
from datetime import UTC, datetime
from functools import cache
from uuid import uuid4

import structlog
from bugpilot_core import connections, navigation_store, recordings
from bugpilot_core.agent import run_agent
from bugpilot_core.cases import SavedTestsRequest
from bugpilot_core.config import Settings
from bugpilot_core.contracts import RunRequest
from bugpilot_core.database import Event, Project, Run, Store
from bugpilot_core.journeys import JourneyRequest, run_journey
from bugpilot_core.knowledge import search as search_knowledge
from bugpilot_core.knowledge_records import sync as sync_knowledge
from bugpilot_core.lifecycle import claim, finish, heartbeat
from bugpilot_core.saved_tests import NothingToRun, run_saved_tests
from bugpilot_core.security import PolicyError, SiteNotFound
from bugpilot_core.sign_in import SignIn, forget
from bugpilot_core.telemetry import configure_logging
from bugpilot_core.workflow_store import KINDS, approved_rules, record, reserve_press
from celery import Celery
from celery.signals import worker_ready
from celery.worker.control import inspect_command
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from bugpilot_worker.checkpoints import ThreadedSaver

environment = Settings()
log = configure_logging("worker", environment.log_level)
app = Celery("bugpilot", broker=environment.redis_url)
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # A run may take an hour, and before it a person may need time to sign in.
    task_soft_time_limit=4100,
    task_time_limit=4130,
    # Redis hands a task to another worker when it is not done after this time.
    broker_transport_options={"visibility_timeout": 7200},
    broker_connection_retry_on_startup=True,
    # Structured logs are already JSON lines; Celery must not wrap them in its own format.
    worker_redirect_stdouts=False,
)
LOGGED_EVENTS = {"tool_failed", "tool_rejected", "planner_failed", "recovery",
                 "knowledge_unavailable", "regression_executed"}


@cache
def browser_version() -> str | None:
    """Start the browser once, because an installed file alone proves little."""
    from playwright.sync_api import Error, sync_playwright
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            version = browser.version
            browser.close()
            return version
    except Error as exc:
        log.error("browser_missing", error=str(exc).splitlines()[0][:300])
        return None


@worker_ready.connect
def check_browser(**_) -> None:
    """A worker without a browser should say so when it starts, not in the middle of a run."""
    browser_version()


@inspect_command()
def browser_status(_state) -> dict:
    """Answers the setup page of the dashboard."""
    return {"browser": browser_version()}


@app.task(name="bugpilot.execute")
def execute(run_id: str, generation: int = 0):
    store = Store(environment.database_url)
    try:
        _execute(store, run_id, generation)
    finally:
        store.engine.dispose()


def _execute(store: Store, run_id: str, generation: int) -> None:
    owner = str(uuid4())
    if not claim(store, run_id, generation, owner):
        log.info("run_delivery_ignored", run_id=run_id, generation=generation)
        return
    with store.session() as session:
        run = session.get(Run, run_id)
        assert run
        project = session.get(Project, run.project_id)
        assert project
        session.expunge(project)
        url = project.url
        tests = (SavedTestsRequest.model_validate(run.request)
                 if run.request.get("kind") == "tests" else None)
        journey = (JourneyRequest.model_validate(run.request)
                   if run.request.get("kind") == "journey" else None)
        request = None if tests or journey else RunRequest.model_validate(run.request)
        resume_report = run.resume_state if generation > 0 else None
        if resume_report and resume_report.get("recover_graph"):
            reserved = session.scalars(select(Event.payload).where(
                Event.run_id == run_id, Event.kind == "write_intent"))
            resume_report = {**resume_report, "reserved": [p["execution"] for p in reserved]}
        created_at = run.created_at
    # Read for each run, so that a key which was saved a moment ago is used.
    settings = connections.apply(store, environment)
    structlog.contextvars.bind_contextvars(run_id=run_id, generation=generation)
    log.info(
        "run_started", resumed=resume_report is not None,
        queue_seconds=None if resume_report
        else round((datetime.now(UTC) - created_at).total_seconds(), 2),
    )

    def control():
        with store.session() as session:
            item = session.get(Run, run_id)
            if item is None or item.lease_owner != owner:
                return "cancel_requested"
            return item.status

    def emit(kind, payload):
        if kind == "write_intent":
            reserve_press(store, run_id, owner, **payload)
            return
        if kind in KINDS:
            # With its rows and its event in one transaction. The run goes on when it is stored.
            record(store, run_id, kind, payload, owner=owner)
        elif kind not in {"completed", "paused"}:
            store.event(run_id, kind, payload)
        if kind in LOGGED_EVENTS:
            log.warning(kind, **{key: value for key, value in payload.items()
                                 if isinstance(value, str | int | float)})

    async def signed_in[T: RunRequest | JourneyRequest](asked: T) -> T:
        """The same request with the login that a person made for it, if the site needs one."""
        # An environment has its own address and its own logins.
        if not asked.ask_sign_in or resume_report or getattr(asked, "environment_id", None):
            return asked
        reference = await SignIn(
            run_id, project, settings, store, emit, control).run(asked.credential_reference)
        if reference == asked.credential_reference:
            return asked
        # A paused run continues with this login, and so does a repeated one.
        with store.session.begin() as session:
            item = session.get(Run, run_id)
            if item:
                item.request = {**item.request, "credential_reference": reference}
        return asked.model_copy(update={"credential_reference": reference})

    def look_up(query: str) -> list[dict]:
        """Everything that the project knows about a question. The index is brought up to date once,
        so that all decisions of this run are based on the same texts."""
        if not synced:
            synced.append(sync_knowledge(store, project.id))
        return search_knowledge(store, project.id, query)

    synced: list[dict] = []

    async def work():
        async def renew():
            while True:
                await asyncio.sleep(5)
                if not await asyncio.to_thread(heartbeat, store, run_id, owner):
                    raise RuntimeError("Worker lease lost")

        async def agent():
            if tests:
                return await run_saved_tests(run_id, project, tests, settings, store, emit,
                                             control, resume_report)
            if journey:
                return await run_journey(run_id, project, await signed_in(journey), settings,
                                         store, emit, control)
            assert request
            ready = await signed_in(request)
            dsn = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
            with ThreadedSaver.from_conn_string(dsn) as saver:
                return await run_agent(
                    run_id,
                    url,
                    ready,
                    settings,
                    emit,
                    lambda: control() == "cancel_requested",
                    checkpointer=saver,
                    control=control,
                    resume_report=resume_report,
                    retrieve_context=look_up,
                    requirements=approved_rules(store, project.id),
                    navigation=navigation_store.load(
                        store, project.id, bool(ready.credential_reference)),
                )

        execution, renewal = asyncio.create_task(agent()), asyncio.create_task(renew())
        try:
            done, _ = await asyncio.wait({execution, renewal}, return_when=asyncio.FIRST_COMPLETED)
            if renewal in done:
                await renewal
                raise RuntimeError("Heartbeat stopped")
            return await execution
        finally:
            for task in (execution, renewal):
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    report: dict
    try:
        report = asyncio.run(work())
    except (NothingToRun, LookupError, SiteNotFound, PolicyError) as exc:
        report = {"status": "failed", "error": str(exc)}
    except Exception as exc:
        report = {"status": "interrupted", "error": type(exc).__name__}
    if tests:
        report = {"kind": "tests", **report}
    elif journey:
        report = {"kind": "journey", **report}
    # The value tables have a table of their own. A paused run needs them to go on.
    if report["status"] != "paused":
        report.pop("cases", None)
    try:
        recordings.keep(store, run_id, settings.artifact_dir / run_id)
    except (OSError, SQLAlchemyError) as exc:
        # The files stay, and they are shown from there.
        log.warning("recordings_not_stored", error=type(exc).__name__)
    stored = finish(store, run_id, owner, report)
    if stored and report["status"] != "paused":
        forget(store, settings, run_id, project.id)
    log.info(
        "run_finished", status=report["status"], error=report.get("error"), report_stored=stored,
        tools=report.get("tools"), model_calls=report.get("model_calls"),
        tokens=report.get("tokens"), estimated_cost_usd=report.get("estimated_cost_usd"),
        elapsed_seconds=report.get("elapsed_seconds"), findings=len(report.get("findings", [])),
        failures=report.get("reliability", {}).get("failures_by_class"),
    )
    structlog.contextvars.clear_contextvars()
