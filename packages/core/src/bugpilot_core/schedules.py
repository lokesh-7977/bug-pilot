"""Runs that start by themselves."""
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from croniter import croniter
from pydantic import Field, field_validator, model_validator
from sqlalchemy import select

from bugpilot_core.cases import SavedTestsRequest
from bugpilot_core.config import Settings
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import AuditLog, Project, Run, Schedule, Store
from bugpilot_core.launch import start_page_checks, start_tests
from bugpilot_core.lifecycle import STREAMING

SHORTEST = timedelta(minutes=5)


class ScheduleInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    # Five fields: minute, hour, day of month, month, day of week.
    cron: str = Field(max_length=100)
    timezone: str = Field(default="UTC", max_length=60)
    kind: Literal["tests", "pages"] = "tests"
    # For tests: one suite, or every approved test.
    suite_id: str | None = None
    environment_id: str | None = None
    allow_writes: bool = False
    concurrency: int = Field(default=1, ge=1, le=4)
    enabled: bool = True

    @field_validator("timezone")
    @classmethod
    def known(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as exc:
            raise ValueError("This time zone is not known. Use a name such as Europe/Berlin") from exc
        return value

    @model_validator(mode="after")
    def sensible(self):
        if len(self.cron.split()) != 5 or not croniter.is_valid(self.cron):
            raise ValueError("Use five cron fields, such as 0 6 * * 1-5")
        moment, times = datetime.now(UTC), []
        for _ in range(12):
            moment = next_time(self.cron, self.timezone, moment)
            times.append(moment)
        if any(b - a < SHORTEST for a, b in zip(times, times[1:], strict=False)):
            raise ValueError("Leave at least five minutes between runs")
        return self


def next_time(cron: str, timezone: str, after: datetime) -> datetime:
    """Follows the local clock, so 06:00 stays 06:00 when summer time starts or ends."""
    local = after.astimezone(ZoneInfo(timezone))
    return croniter(cron, local).get_next(datetime).astimezone(UTC)


def run_due(store: Store, settings: Settings, at: datetime | None = None) -> list[str]:
    """Start what is due. After downtime a schedule runs once, not once for each missed time."""
    started: list[str] = []
    while True:
        moment = at or datetime.now(UTC)
        with store.session.begin() as session:
            due = session.scalar(
                select(Schedule).where(Schedule.enabled.is_(True), Schedule.next_run_at <= moment)
                .order_by(Schedule.next_run_at).with_for_update(skip_locked=True).limit(1))
            if due is None:
                return started
            due.next_run_at = next_time(due.cron, due.timezone, moment)
            due.checked_at = moment
            previous = session.get(Run, due.last_run_id) if due.last_run_id else None
            if previous and previous.status in STREAMING:
                due.note = "Skipped, because the previous run had not ended"
                continue
            project = session.get(Project, due.project_id)
            assert project
            try:
                # A refusal must not undo the new next_run_at, or it would repeat at once.
                with session.begin_nested():
                    run = start(session, settings, project, due)
            except (ValueError, LookupError) as exc:
                due.note = f"Could not start: {exc}"[:500]
                continue
            due.last_run_id, due.note = run.id, ""
            session.add(AuditLog(actor="schedule", action="run.create", resource=run.id))
            started.append(run.id)


def start(session, settings: Settings, project: Project, schedule: Schedule) -> Run:
    if schedule.kind == "pages":
        return start_page_checks(session, settings, project, f"Scheduled: {schedule.name}")
    return start_tests(session, settings, project, SavedTestsRequest(
        project_id=project.id, objective=f"Scheduled: {schedule.name}",
        suite_id=schedule.suite_id, environment_id=schedule.environment_id,
        allow_writes=schedule.allow_writes, concurrency=schedule.concurrency,
        trigger="schedule",
    ))
