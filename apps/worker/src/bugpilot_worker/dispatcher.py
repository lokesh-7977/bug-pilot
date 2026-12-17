"""Run separately from Celery so broker outages cannot prevent outbox recovery."""

import signal
import threading
import time

from bugpilot_core.config import Settings
from bugpilot_core.database import Store
from bugpilot_core.lifecycle import publish_pending, reconcile_expired
from bugpilot_core.notifications import deliver
from bugpilot_core.retention import purge_artifacts
from bugpilot_core.schedules import run_due
from bugpilot_core.telemetry import configure_logging
from celery import Celery

RETENTION_INTERVAL_SECONDS = 3600


def automate(store: Store, settings: Settings, stopping: threading.Event, log) -> None:
    """Schedules and notifications. A slow receiver must not delay the runs themselves."""
    while not stopping.is_set():
        try:
            if started := run_due(store, settings):
                log.info("scheduled_runs_started", runs=len(started))
            if sent := deliver(store, settings):
                log.info("notifications_sent", messages=sent)
        except Exception as exc:
            log.error("automation_retry", error=type(exc).__name__)
        stopping.wait(5)


def main():
    settings = Settings()
    log = configure_logging("dispatcher", settings.log_level)
    store = Store(settings.database_url)
    broker = Celery("bugpilot-dispatcher", broker=settings.redis_url)
    broker.conf.broker_connection_timeout = 3
    stopping = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stopping.set())
    log.info("dispatcher_started", artifact_retention_days=settings.artifact_retention_days)
    next_purge = time.monotonic()
    helper = threading.Thread(target=automate, args=(store, settings, stopping, log), daemon=True)
    helper.start()
    while not stopping.is_set():
        try:
            if expired := reconcile_expired(store):
                log.warning("expired_leases_interrupted", runs=expired)
            if sent := publish_pending(store, broker):
                log.info("runs_dispatched", runs=sent)
            if time.monotonic() >= next_purge:
                next_purge = time.monotonic() + RETENTION_INTERVAL_SECONDS
                if purged := purge_artifacts(store, settings):
                    log.info("artifacts_purged", runs=len(purged))
        except Exception as exc:
            log.error("dispatcher_retry", error=type(exc).__name__)
        stopping.wait(2)
    helper.join(timeout=10)
    log.info("dispatcher_stopped")


if __name__ == "__main__":
    main()
