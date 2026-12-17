"""Schedules, notifications and the quality gate."""
from datetime import UTC, datetime
from typing import Annotated, Literal

from bugpilot_core import notifications
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    Channel,
    Delivery,
    Environment,
    Project,
    Run,
    Schedule,
    Suite,
)
from bugpilot_core.lifecycle import publish_pending
from bugpilot_core.notifications import ChannelInput
from bugpilot_core.quality import Rules, Verdict, judge
from bugpilot_core.schedules import ScheduleInput, next_time, start
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth
from bugpilot_api.testing import StartedRun

router = APIRouter()


@router.get("/runs/{run_id}/gate", response_model=Verdict)
def quality_gate(run_id: str, rules: Annotated[Rules, Query()], who: Auth):
    """Is this run good enough to release? The same answer that CI gets."""
    with api.store.session() as session:
        return judge(session, api.owned_run(session, who, run_id), rules)


# Schedules

class ScheduleView(ScheduleInput):
    id: str
    project_id: str
    next_run_at: datetime
    last_run_id: str | None
    last_run_status: str | None
    note: str


def schedule_view(session: Session, row: Schedule) -> dict:
    run = session.get(Run, row.last_run_id) if row.last_run_id else None
    return {**{name: getattr(row, name) for name in ScheduleView.model_fields
               if name != "last_run_status"}, "last_run_status": run.status if run else None}


def owned_schedule(session: Session, who: api.Principal, schedule_id: str) -> Schedule:
    row = session.get(Schedule, schedule_id)
    if row is None:
        raise HTTPException(404, "Schedule not found")
    api.owned_project(session, who, row.project_id, "Schedule not found")
    return row


def store_schedule(session: Session, row: Schedule, body: ScheduleInput) -> dict:
    for table, wanted in ((Suite, body.suite_id), (Environment, body.environment_id)):
        found = session.get(table, wanted) if wanted else None
        if wanted and (found is None or found.project_id != row.project_id):
            raise HTTPException(422, f"This {table.__name__.lower()} is not part of the project")
    for name, value in body.model_dump().items():
        setattr(row, name, value)
    row.next_run_at, row.note = next_time(body.cron, body.timezone, datetime.now(UTC)), ""
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "A schedule with this name exists already") from exc
    return schedule_view(session, row)


@router.get("/projects/{project_id}/schedules", response_model=list[ScheduleView])
def schedules(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        return [schedule_view(session, row) for row in session.scalars(
            select(Schedule).where(Schedule.project_id == project_id).order_by(Schedule.name))]


@router.post("/projects/{project_id}/schedules", response_model=ScheduleView, status_code=201)
def add_schedule(project_id: str, body: ScheduleInput, who: Auth):
    with api.store.session.begin() as session:
        api.owned_project(session, who, project_id)
        result = store_schedule(session, Schedule(project_id=project_id), body)
    api.store.audit(who.actor, "schedule.create", result["id"])
    return result


@router.put("/schedules/{schedule_id}", response_model=ScheduleView)
def update_schedule(schedule_id: str, body: ScheduleInput, who: Auth):
    with api.store.session.begin() as session:
        result = store_schedule(session, owned_schedule(session, who, schedule_id), body)
    api.store.audit(who.actor, "schedule.update", schedule_id)
    return result


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, who: Auth):
    with api.store.session.begin() as session:
        session.delete(owned_schedule(session, who, schedule_id))
    api.store.audit(who.actor, "schedule.delete", schedule_id)
    return {"status": "deleted"}


@router.post("/schedules/{schedule_id}/run", response_model=StartedRun, status_code=201)
def run_schedule(schedule_id: str, who: Auth):
    """Start it now, exactly as it would start by itself."""
    with api.store.session.begin() as session:
        row = owned_schedule(session, who, schedule_id)
        project = session.get(Project, row.project_id)
        assert project
        api.check_environment(session, who, project, row.environment_id)
        api.check_active_runs(session, who, project)
        try:
            run = start(session, api.settings, project, row)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        row.last_run_id, row.note, run_id = run.id, "", run.id
    api.store.audit(who.actor, "run.create", run_id)
    publish_pending(api.store, api.queue)
    return {"run_id": run_id, "status": "queued"}


# Notifications

class DeliveryView(StrictModel):
    status: Literal["pending", "sent", "failed"]
    attempts: int
    last_error: str | None
    created_at: datetime


class ChannelView(StrictModel):
    id: str
    project_id: str
    name: str
    kind: Literal["webhook", "slack"]
    host: str
    signed: bool
    when: Literal["always", "problems"]
    enabled: bool
    last_delivery: DeliveryView | None


def channel_view(session: Session, row: Channel) -> dict:
    last = session.scalar(select(Delivery).where(Delivery.channel_id == row.id)
                          .order_by(Delivery.created_at.desc()).limit(1))
    return {
        **{name: getattr(row, name) for name in ChannelView.model_fields if name != "last_delivery"},
        "last_delivery": {name: getattr(last, name) for name in DeliveryView.model_fields}
        if last else None,
    }


def owned_channel(session: Session, who: api.Principal, channel_id: str) -> Channel:
    row = session.get(Channel, channel_id)
    if row is None:
        raise HTTPException(404, "Notification not found")
    api.owned_project(session, who, row.project_id, "Notification not found")
    return row


def store_channel(
    session: Session, project_id: str, body: ChannelInput, row: Channel | None = None,
) -> dict:
    try:
        return channel_view(session, notifications.save(
            session, api.settings, project_id, body, row))
    except IntegrityError as exc:
        raise HTTPException(409, "A notification with this name exists already") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/projects/{project_id}/notifications", response_model=list[ChannelView])
def channels(project_id: str, who: Auth):
    with api.store.session() as session:
        api.owned_project(session, who, project_id)
        return [channel_view(session, row) for row in session.scalars(
            select(Channel).where(Channel.project_id == project_id).order_by(Channel.name))]


@router.post("/projects/{project_id}/notifications", response_model=ChannelView, status_code=201)
def add_channel(project_id: str, body: ChannelInput, who: Auth):
    with api.store.session.begin() as session:
        api.owned_project(session, who, project_id)
        result = store_channel(session, project_id, body)
    api.store.audit(who.actor, "notification.create", result["id"])
    return result


@router.put("/notifications/{channel_id}", response_model=ChannelView)
def update_channel(channel_id: str, body: ChannelInput, who: Auth):
    with api.store.session.begin() as session:
        row = owned_channel(session, who, channel_id)
        result = store_channel(session, row.project_id, body, row)
    api.store.audit(who.actor, "notification.update", channel_id)
    return result


@router.delete("/notifications/{channel_id}")
def delete_channel(channel_id: str, who: Auth):
    with api.store.session.begin() as session:
        row = owned_channel(session, who, channel_id)
        session.execute(delete(Delivery).where(Delivery.channel_id == row.id))
        session.delete(row)
    api.store.audit(who.actor, "notification.delete", channel_id)
    return {"status": "deleted"}


@router.post("/notifications/{channel_id}/test", status_code=202)
def test_channel(channel_id: str, who: Auth):
    """Queue an example message. The result appears as the last delivery."""
    with api.store.session.begin() as session:
        row = owned_channel(session, who, channel_id)
        project = session.get(Project, row.project_id)
        assert project
        session.add(Delivery(channel_id=row.id, payload={
            "event": "test", "run_id": "", "objective": "Test message", "project_id": project.id,
            "project": project.name, "status": "completed", "gate": "passed", "reasons": [],
            "tests": None, "new_findings": [], "reopened_findings": []}))
    return {"status": "queued"}
