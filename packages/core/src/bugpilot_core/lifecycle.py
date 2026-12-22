"""Durable dispatch, fencing and run state transitions shared by API and workers."""

from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import select, update

from bugpilot_core.database import Dispatch, Event, Run, Store
from bugpilot_core.finding_store import record_report
from bugpilot_core.notifications import announce
from bugpilot_core.workflow_store import abandon, wrap

ACTIVE = {"running", "pause_requested", "cancel_requested"}
STREAMING = ACTIVE | {"queued", "paused"}  # Every status that is not final.
WATCHABLE = ACTIVE | {"queued"}
# The newest picture of a running browser. The worker replaces it, and the API passes it on.
LIVE_NAME, LIVE_PAUSE = "live.jpg", 0.2
# Where the pointer of that browser went last, next to the picture.
HANDS_NAME = "live.json"
# The API touches this file while somebody watches. Only then does the browser work slowly enough to
# be followed.
WATCHED_NAME, WATCHED_SECONDS = "live.watched", 6


class Broker(Protocol):
    def send_task(self, name: str, args: list, **kwargs): ...


def publish_pending(store: Store, broker: Broker, limit: int = 20) -> int:
    """Broker ACK + DB commit can duplicate delivery; generation-fenced claims handle that."""
    sent = 0
    for _ in range(limit):
        with store.session.begin() as session:
            dispatch = session.scalar(
                select(Dispatch)
                .where(Dispatch.status == "pending", Dispatch.available_at <= datetime.now(UTC))
                .order_by(Dispatch.available_at)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if dispatch is None:
                break
            run = session.get(Run, dispatch.run_id)
            if run is None or run.generation != dispatch.generation or run.status != "queued":
                dispatch.status = "obsolete"
                continue
            dispatch.attempts += 1
            try:
                broker.send_task(
                    "bugpilot.execute",
                    args=[run.id, dispatch.generation],
                    task_id=dispatch.id,
                    retry=False,
                )
            except Exception as exc:
                dispatch.last_error = type(exc).__name__
                dispatch.available_at = datetime.now(UTC) + timedelta(
                    seconds=min(60, 2 ** min(dispatch.attempts, 6))
                )
                # Persist backoff before trying any other item; no secrets in errors.
                break
            dispatch.status = "sent"
            dispatch.last_error = None
            sent += 1
    return sent


def claim(store: Store, run_id: str, generation: int, owner: str, lease_seconds: int = 30) -> bool:
    with store.session.begin() as session:
        return (
            session.scalar(
                update(Run)
                .where(
                    Run.id == run_id,
                    Run.status == "queued",
                    Run.generation == generation,
                )
                .values(
                    status="running",
                    lease_owner=owner,
                    lease_until=datetime.now(UTC) + timedelta(seconds=lease_seconds),
                )
                .returning(Run.id)
            )
            is not None
        )


def heartbeat(store: Store, run_id: str, owner: str, lease_seconds: int = 30) -> bool:
    now = datetime.now(UTC)
    with store.session.begin() as session:
        return (
            session.scalar(
                update(Run)
                .where(
                    Run.id == run_id,
                    Run.lease_owner == owner,
                    Run.status.in_(ACTIVE),
                )
                .values(
                    lease_until=now + timedelta(seconds=lease_seconds), last_heartbeat=now
                )
                .returning(Run.id)
            )
            is not None
        )


def finish(store: Store, run_id: str, owner: str, report: dict) -> bool:
    with store.session.begin() as session:
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if not run or run.lease_owner != owner or run.status not in ACTIVE:
            return False
        final = {**report}
        if run.status == "cancel_requested":
            final["status"] = "cancelled"
        run.status, run.report = final["status"], final
        if final["status"] == "paused":
            run.resume_state = final
        elif final["status"] not in {"interrupted", "budget_exhausted"}:
            run.resume_state = None
        run.consecutive_failures = final.get("failures", run.consecutive_failures)
        run.lease_owner = run.lease_until = None
        if run.status != "paused":
            abandon(session, run, final.get("error") or "The run ended before this")
            record_report(session, run, final)
            wrap(session, run, final)
            announce(session, run)
        session.add(
            Event(
                run_id=run.id,
                kind="paused" if run.status == "paused" else "completed",
                payload=final,
            )
        )
        return True


def reconcile_expired(store: Store) -> int:
    """Never replay an uncertain browser side effect after worker loss."""
    count = 0
    with store.session.begin() as session:
        expired = session.scalars(
            select(Run)
            .where(
                Run.status.in_(ACTIVE),
                Run.lease_until < datetime.now(UTC),
            )
            .with_for_update(skip_locked=True)
        )
        for run in expired:
            if (run.status == "running" and run.request.get("whole_site")
                    and (run.resume_state or {}).get("recover_graph")
                    and run.consecutive_failures < 2):
                run.generation += 1
                run.consecutive_failures += 1
                run.lease_owner = run.lease_until = None
                run.status = "queued"
                session.add(Dispatch(run_id=run.id, generation=run.generation))
                session.add(Event(run_id=run.id, kind="recovery_queued",
                                  payload={"generation": run.generation}))
                count += 1
                continue
            run.status = "interrupted"
            run.lease_owner = run.lease_until = None
            run.report = {
                **run.report,
                "status": "interrupted",
                "error": "Worker lease expired; side effects require manual reconciliation",
            }
            run.consecutive_failures += 1
            run.report["consecutive_failures"] = run.consecutive_failures
            run.report["max_runtime_seconds"] = run.max_runtime_seconds
            abandon(session, run, "The worker that executed the run was lost")
            session.add(Event(run_id=run.id, kind="completed", payload=run.report))
            announce(session, run)
            count += 1
    return count


def transition(store: Store, run_id: str, action: str) -> str:
    with store.session.begin() as session:
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run is None:
            raise KeyError("Run not found")
        if action == "cancel":
            if run.status in {"queued", "paused"}:
                run.status = "cancelled"
                run.report = {**run.report, "status": "cancelled"}
                abandon(session, run, "The run was cancelled")
                session.add(Event(run_id=run.id, kind="completed", payload=run.report))
            elif run.status in ACTIVE:
                run.status = "cancel_requested"
        elif action == "pause":
            if run.status == "running":
                run.status = "pause_requested"
            elif run.status not in {"paused", "pause_requested"}:
                raise ValueError("Only a running execution can pause")
        elif action == "resume":
            if run.status != "paused":
                raise ValueError("Only a safely paused execution can resume")
            if run.resume_state is None:
                raise ValueError("Durable resume state is missing")
            if run.consecutive_failures >= 3:
                raise ValueError("Automatic recovery limit reached; operator review is required")
            if float(run.resume_state.get("elapsed_seconds", 0)) >= run.max_runtime_seconds:
                raise ValueError("The run runtime budget is exhausted")
            # The worker restores elapsed time from resume_state and subtracts it from the
            # original budget, so the request must stay unchanged here.
            run.generation += 1
            run.status = "queued"
            session.add(Dispatch(run_id=run.id, generation=run.generation))
            session.add(
                Event(run_id=run.id, kind="resumed", payload={"generation": run.generation})
            )
        else:
            raise ValueError("Unknown action")
        return run.status
