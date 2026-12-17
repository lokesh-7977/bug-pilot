from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from bugpilot_core.browser import BudgetExceeded, Meter
from bugpilot_core.contracts import Budget
from bugpilot_core.database import Base, Dispatch, Project, Run, Store
from bugpilot_core.lifecycle import (
    claim,
    finish,
    heartbeat,
    publish_pending,
    reconcile_expired,
    transition,
)
from sqlalchemy import select


@pytest.fixture
def store(tmp_path, database_url):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    with store.session.begin() as session:
        session.add(Project(id="project", name="Demo", url="http://localhost:3001"))
        session.flush()
        session.add(Run(id="run", project_id="project", request={"objective": "Test"}))
        session.flush()
        session.add(Dispatch(run_id="run", generation=0))
    yield store
    store.engine.dispose()


class Broker:
    def __init__(self, fail=False):
        self.fail, self.deliveries = fail, []

    def send_task(self, name, args, **kwargs):
        if self.fail:
            raise ConnectionError("Sensitive broker message must not be persisted")
        self.deliveries.append(args)


def test_broker_failure_preserves_outbox_for_retry(store):
    assert publish_pending(store, Broker(fail=True)) == 0
    with store.session.begin() as session:
        dispatch = session.scalar(select(Dispatch))
        assert dispatch.status == "pending"
        assert dispatch.attempts == 1
        assert dispatch.last_error == "ConnectionError"
        dispatch.available_at = datetime.now(UTC) - timedelta(seconds=1)
    broker = Broker()
    assert publish_pending(store, broker) == 1
    assert publish_pending(store, broker) == 0
    assert broker.deliveries == [["run", 0]]


def test_duplicate_delivery_and_stale_completion_are_fenced(store):
    assert claim(store, "run", 0, "worker-1")
    assert not claim(store, "run", 0, "worker-2")
    assert heartbeat(store, "run", "worker-1")
    assert not finish(store, "run", "worker-2", {"status": "completed"})
    assert transition(store, "run", "cancel") == "cancel_requested"
    assert finish(store, "run", "worker-1", {"status": "completed"})
    with store.session() as session:
        assert session.get(Run, "run").status == "cancelled"


def test_paused_resume_uses_new_generation(store):
    assert claim(store, "run", 0, "worker-1")
    assert transition(store, "run", "pause") == "pause_requested"
    assert finish(store, "run", "worker-1", {"status": "paused"})
    assert transition(store, "run", "resume") == "queued"
    assert not claim(store, "run", 0, "stale-delivery")
    assert claim(store, "run", 1, "worker-2")
    with pytest.raises(ValueError):
        transition(store, "run", "resume")


def test_checkpoint_recovery_is_bounded_and_fences_old_generations(store):
    with store.session.begin() as session:
        run = session.get(Run, "run")
        run.request = {**run.request, "whole_site": True}
        run.resume_state = {"recover_graph": True}
    for generation in range(3):
        owner = f"worker-{generation}"
        assert claim(store, "run", generation, owner, lease_seconds=-1)
        assert reconcile_expired(store) == 1
        assert reconcile_expired(store) == 0
        assert not finish(store, "run", owner, {"status": "completed"})
        assert not claim(store, "run", generation, "redelivered")
    with store.session() as session:
        assert session.get(Run, "run").status == "interrupted"
        assert sorted(session.scalars(select(Dispatch.generation))) == [0, 1, 2]


def test_worker_loss_is_interrupted_not_replayed(store):
    assert claim(store, "run", 0, "worker", lease_seconds=-1)
    assert reconcile_expired(store) == 1
    assert not heartbeat(store, "run", "worker")
    assert not finish(store, "run", "worker", {"status": "completed"})
    assert not claim(store, "run", 0, "replacement")
    with pytest.raises(ValueError):
        transition(store, "run", "resume")


def test_cancellation_before_dispatch_prevents_publication(store):
    assert transition(store, "run", "cancel") == "cancelled"
    broker = Broker()
    assert publish_pending(store, broker) == 0
    assert broker.deliveries == []


def test_cost_reservation_and_checkpoint_counters():
    meter = Meter(Budget(max_cost_usd=0.01))
    assert meter.reserve_model(2000, Decimal("3")) == Decimal("0.006")
    with pytest.raises(BudgetExceeded, match="USD"):
        meter.reserve_model(2000, Decimal("3"))
    restored = Meter(meter.budget)
    restored.restore(meter.snapshot())
    assert restored.cost == Decimal("0.006")
    assert restored.tokens == 2000
    assert restored.model_calls == 1
    with pytest.raises(BudgetExceeded, match="USD"):
        restored.reserve_model(2000, Decimal("3"))
