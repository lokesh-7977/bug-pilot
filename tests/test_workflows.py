"""One workflow after the other, complete value tables, and reports that are stored before the next."""
import csv
import io
import json
import subprocess
import sys

import pytest
from bugpilot_api import main
from bugpilot_core import workflows as flow
from bugpilot_core.config import Settings
from bugpilot_core.contracts import ControlRef, Dataset, FieldInfo, FormInfo, Outcome
from bugpilot_core.data import generate
from bugpilot_core.database import Base, Event, Project, Run, Store, WorkflowCase, WorkflowRecord
from bugpilot_core.deletion import delete_project
from bugpilot_core.lifecycle import claim, finish, reconcile_expired, transition
from bugpilot_core.workflow_store import record, reserve_press
from bugpilot_core.workflows import GateError
from bugpilot_evals.apps.services import Shop
from conftest import add_operator
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError


def form(index: int, button: str, *fields: FieldInfo, opener: str = "") -> FormInfo:
    return FormInfo(
        index=index, submit_label=button, text=button, fields=list(fields),
        page_url="http://localhost/forms",
        reveal=[ControlRef(kind="dialog", role="button", name=opener)] if opener else [])


def text(index: int, label: str, **more) -> FieldInfo:
    return FieldInfo(index=index, label=label, name=label, kind=more.pop("kind", "text"), **more)


VENDOR = form(1, "Save", text(0, "Name", required=True), opener="Add vendor")


def test_skipped_form_has_zero_execution_coverage():
    item = flow.form_workflow(1, VENDOR, "Submission not authorized")
    flow.gate(item, [], [])
    assert len(item["coverage"]) == 12
    for row in item["coverage"]:
        assert row["planned"] == row["executed"] == 0
        assert row["reason"] == item["reason"]


ORDER = form(0, "Create order", text(0, "Vendor", kind="combobox", required=True),
             text(1, "Amount", kind="number", required=True, min_value="1", max_value="10"))


def queue() -> list[dict]:
    items = [flow.form_workflow(1, ORDER), flow.form_workflow(2, VENDOR)]
    flow.link(items, [ORDER, VENDOR])
    return items


def test_a_form_waits_for_the_form_that_creates_what_it_needs():
    items = queue()
    assert items[0]["depends_on"] == ["w2"] and items[1]["depends_on"] == []
    assert items[1]["name"] == "Add vendor"
    assert flow.following(items)["id"] == "w2"
    items[1]["status"] = "completed"
    assert flow.following(items)["id"] == "w1"
    items[0]["status"] = "blocked"
    assert flow.following(items) is None


def rows_for(item: dict, shape: FormInfo) -> list[dict]:
    return [flow.form_row(item, dataset, shape)
            for dataset in generate([shape], 10, unusual=True)]


def test_every_kind_of_test_has_a_row_or_a_reason():
    item = queue()[0]
    rows = rows_for(item, ORDER)
    assert {"positive", "missing", "boundary", "error"} <= {row["category"] for row in rows}
    assert all(row["expected"] and row["oracle"] and row["preconditions"] for row in rows)
    matrix = flow.coverage(item, rows)
    assert [entry["category"] for entry in matrix] == list(flow.CATEGORIES)
    assert all(bool(entry["planned"]) != bool(entry["reason"]) for entry in matrix)


def test_what_was_not_executed_is_never_passed():
    item = {**queue()[0], "status": "running", "began": 0, "cost_before": 0}
    rows = rows_for(item, ORDER)
    with pytest.raises(GateError, match="without an outcome"):
        flow.gate(item, rows, [])
    rows[0]["status"] = "passed"
    done, closed = flow.close(item, rows, [], 100, 0.0, "The time is used up")
    flow.gate(done, closed, [])
    assert done["status"] == "partial"
    assert done["counts"] == {"passed": 1, "skipped": len(rows) - 1}
    assert closed[1]["actual"] == "The time is used up"
    # A defect that nobody looked at again keeps the workflow open.
    with pytest.raises(GateError, match="not looked at again"):
        flow.gate({**done, "findings": ["f"]}, closed, [{"id": "f", "verification": {}}])


def test_values_in_the_table_hide_passwords_and_name_what_stays():
    shape = form(0, "Create user", text(0, "Login", required=True),
                 text(1, "Password", kind="password", required=True))
    item = flow.form_workflow(1, shape)
    dataset = Dataset(id="f0-positive", form_index=0, title="Correct values", seed=1,
                      values={"0": "QA User 7", "1": "very-secret"}, expected="accept", source="Form")
    outcome = Outcome(dataset_id="f0-positive", url="http://localhost/", accepted=True, rejected=False,
                      text="", screenshot="", persisted=True,
                      used_values={"Login": "QA User 7", "Password": "very-secret"})
    row = flow.filled(flow.form_row(item, dataset, shape), shape, dataset, {"status": "passed"}, outcome)
    assert "very-secret" not in str(row) and row["values"]["Login"] == "QA User 7"
    done, _ = flow.close(item, [row], [], 1, 0.0)
    assert "1 test record stay" in done["cleanup"] and "QA User 7" in done["cleanup"]
    assert done["status"] == "completed"


# Storage and API

@pytest.fixture
def store(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    with store.session.begin() as session:
        session.add(Project(id="project", name="Demo", url="http://localhost:3001"))
        session.flush()
        session.add(Run(id="run", project_id="project", request={"objective": "Test"}))
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", Settings(
        trusted_local_mode=True, allowed_origins="http://localhost:3001",
        artifact_dir=tmp_path, database_url=database_url))
    yield store
    store.engine.dispose()


@pytest.mark.parametrize("after", [False, True])
def test_process_loss_around_real_write(store, database_url, after):
    assert claim(store, "run", 0, "first", lease_seconds=120)
    child = """
import json, os, sys, httpx
from bugpilot_core.database import Store
from bugpilot_core.workflow_store import reserve_press
dsn, address, after = json.load(sys.stdin)
reserve_press(Store(dsn), "run", "first", "order", 0)
if after:
    httpx.post(address+"/orders", json={"quantity": 1}, trust_env=False).raise_for_status()
os._exit(73)
"""
    with Shop() as shop:
        process = subprocess.run([sys.executable, "-c", child], text=True, timeout=60,
                                 input=json.dumps([database_url, shop.url, after]), capture_output=True)
        assert process.returncode == 73
        with store.session.begin() as session:
            session.get(Run, "run").lease_owner = "second"
        with pytest.raises(RuntimeError, match="Manual review"):
            reserve_press(store, "run", "second", "order", 0)
        assert len(shop.changes) == int(after)
        assert shop.data["stock"] == 5 - int(after)


def test_submission_intent_survives_worker_loss(store):
    assert claim(store, "run", 0, "first")
    reserve_press(store, "run", "first", "case1", 0)
    with store.session.begin() as session:
        session.get(Run, "run").lease_owner = "second"
    with pytest.raises(RuntimeError, match="Manual review"):
        reserve_press(store, "run", "second", "case1", 0)
    with pytest.raises(RuntimeError, match="Inactive"):
        reserve_press(store, "run", "first", "case1", 1)
    reserve_press(store, "run", "second", "case1-verification", 0)


def started(store: Store, number: int = 1) -> tuple[dict, list[dict]]:
    shape = [ORDER, VENDOR][number - 1]
    item = {**flow.form_workflow(number, shape), "status": "running"}
    rows = rows_for(item, shape)
    record(store, "run", "workflow_started", {"workflow": item, "cases": rows})
    return item, rows


def count(store: Store, table) -> int:
    with store.session() as session:
        return session.scalar(select(func.count()).select_from(table)) or 0


def test_a_report_is_stored_once_with_its_event(store):
    item, rows = started(store)
    rows[0] = {**rows[0], "status": "failed", "actual": "Taken"}
    record(store, "run", "case", rows[0])
    done, rows = flow.close(item, rows, [], 5, 0.0, "Enough")
    before = count(store, Event)
    for _ in range(2):  # The same report, delivered twice.
        record(store, "run", "workflow_report", {"workflow": done, "cases": rows})
    assert count(store, Event) == before + 1
    assert count(store, WorkflowCase) == len(rows)
    with store.session() as session:
        row = session.scalar(select(WorkflowRecord))
        assert row.status == "completed_with_findings" and row.finished_at and row.started_at


def test_the_database_refuses_two_workflows_at_once(store):
    started(store, 1)
    with pytest.raises(IntegrityError):
        started(store, 2)


def test_a_lost_worker_leaves_an_honest_report(store):
    assert claim(store, "run", 0, "worker", lease_seconds=-1)
    record(store, "run", "workflows", {"workflows": queue()})
    item, rows = started(store)
    record(store, "run", "case", {**rows[0], "status": "passed", "cleanup":
                                  "Left in the application: QA Order 1"})
    assert reconcile_expired(store) == 1
    with store.session() as session:
        first, second = session.scalars(select(WorkflowRecord).order_by(WorkflowRecord.position))
        assert first.status == "execution_error" and second.status == "skipped"
        assert first.data["cleanup"].startswith("Unknown") and "QA Order 1" in first.data["cleanup"]
        states = set(session.scalars(select(WorkflowCase.status)))
        assert states == {"passed", "skipped"}


def test_a_cancelled_run_says_so_in_each_workflow(store):
    assert claim(store, "run", 0, "worker")
    record(store, "run", "workflows", {"workflows": queue()})
    started(store)
    assert transition(store, "run", "cancel") == "cancel_requested"
    assert finish(store, "run", "worker", {"status": "completed"})
    with store.session() as session:
        assert set(session.scalars(select(WorkflowRecord.status))) == {"cancelled"}
        assert set(session.scalars(select(WorkflowCase.status))) == {"cancelled"}


def test_the_value_table_can_be_searched_sorted_and_exported(store):
    item, rows = started(store)
    rows[0] = {**rows[0], "status": "passed", "duration_ms": 900, "actual": "100% _sure_"}
    rows[1] = {**rows[1], "status": "failed", "value": "=1+1", "duration_ms": 20}
    record(store, "run", "workflow_report", {
        "workflow": flow.close(item, rows, [], 5, 0.0)[0], "cases": rows})
    with TestClient(main.app) as client:
        assert client.get("/runs/run/cases").status_code == 401
        client.headers["Authorization"] = "Bearer " + "x" * 32
        ask = lambda query: client.get(f"/runs/run/cases{query}").json()  # noqa: E731
        assert ask("")["total"] == len(rows)
        assert [entry["id"] for entry in ask("")["items"]] == [entry["id"] for entry in rows]
        assert ask("?status=failed")["items"][0]["value"] == "=1+1"
        # Signs that mean something to the database are ordinary text here.
        assert ask("?search=100%25%20_s")["total"] == 1 and ask("?search=%25")["total"] == 1
        assert ask("?category=missing")["total"] == sum(r["category"] == "missing" for r in rows)
        slowest = ask("?sort=duration_ms&descending=true&limit=1")
        assert slowest["total"] == len(rows) and slowest["items"][0]["duration_ms"] == 900
        assert ask("?workflow=w9")["total"] == 0
        assert client.get("/runs/run/cases?category=other").status_code == 422
        exported = client.get("/runs/run/cases/export/csv?status=failed")
        table = list(csv.DictReader(io.StringIO(exported.text.removeprefix("\ufeff"))))
        # A spreadsheet must not calculate it.
        assert len(table) == 1 and table[0]["value"] == "'=1+1"
        assert len(client.get("/runs/run/cases/export/json").json()) == len(rows)
        queue_ = client.get("/runs/run/workflows").json()
        assert queue_[0]["id"] == "w1" and queue_[0]["coverage"]
    transition(store, "run", "cancel")
    assert delete_project(store, main.settings, "project") == 1
    assert count(store, WorkflowCase) == count(store, WorkflowRecord) == 0
