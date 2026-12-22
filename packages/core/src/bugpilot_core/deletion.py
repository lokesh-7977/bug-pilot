"""Permanently delete a project with everything derived from it."""
import shutil

from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import delete, select

from bugpilot_core import connections
from bugpilot_core.config import Settings
from bugpilot_core.database import (
    ApiContract,
    Approval,
    Case,
    CaseVersion,
    Channel,
    Delivery,
    Dispatch,
    Environment,
    Event,
    Execution,
    FindingEvent,
    FindingRecord,
    FixPrompt,
    FixPromptFinding,
    HealingEvent,
    KnowledgeChunk,
    NavMove,
    NavPlace,
    ProductFact,
    Project,
    Recording,
    Requirement,
    Run,
    RunInput,
    Schedule,
    SourceSnapshot,
    Store,
    Suite,
    SuiteCase,
    WorkflowCase,
    WorkflowRecord,
)
from bugpilot_core.knowledge import delete_vectors
from bugpilot_core.lifecycle import STREAMING


class ProjectBusy(ValueError):
    """The project still has work in progress."""


def delete_project(store: Store, settings: Settings, project_id: str) -> int:
    """Return the number of deleted runs.

    The project row is locked first, which makes new runs wait. Everything outside the database is
    removed before the rows, so a failure leaves the project listed and the call can be repeated.
    """
    with store.session.begin() as session:
        project = session.get(Project, project_id, with_for_update=True)
        if project is None:
            raise LookupError("Project not found")
        runs = session.execute(
            select(Run.id, Run.status).where(Run.project_id == project_id)
        ).all()
        if any(status in STREAMING for _, status in runs):
            raise ProjectBusy("Cancel the active runs of this project first")
        run_ids = [run_id for run_id, _ in runs]
        if session.scalar(select(Approval.id).where(
            Approval.run_id.in_(run_ids), Approval.status == "executing"
        )):
            raise ProjectBusy("A GitHub action of this project is still executing")

        if session.scalar(select(KnowledgeChunk.id).where(
            KnowledgeChunk.project_id == project_id
        ).limit(1)):
            delete_vectors(connections.apply(store, settings), project_id)
        for run_id in run_ids:
            directory = settings.artifact_dir.resolve() / run_id
            if directory.is_dir():
                shutil.rmtree(directory)
        for path in settings.session_state_dir.resolve().glob(f"{project_id}-*.enc"):
            path.unlink(missing_ok=True)
        if run_ids and store.engine.dialect.name == "postgresql":
            dsn = settings.database_url.replace("postgresql+psycopg://", "postgresql://")
            with PostgresSaver.from_conn_string(dsn) as saver:
                for run_id in run_ids:
                    saver.delete_thread(run_id)

        case_ids = list(session.scalars(select(Case.id).where(Case.project_id == project_id)))
        for case_id in case_ids:
            shutil.rmtree(settings.artifact_dir.resolve() / "baselines" / case_id,
                          ignore_errors=True)
        for table in (HealingEvent, Execution, SuiteCase, CaseVersion):
            session.execute(delete(table).where(table.case_id.in_(case_ids)))
        session.execute(delete(FindingEvent).where(FindingEvent.finding_id.in_(
            select(FindingRecord.id).where(FindingRecord.project_id == project_id))))
        session.execute(delete(FixPromptFinding).where(FixPromptFinding.prompt_id.in_(
            select(FixPrompt.id).where(FixPrompt.project_id == project_id))))
        session.execute(delete(FixPrompt).where(FixPrompt.project_id == project_id))
        session.execute(delete(Delivery).where(Delivery.channel_id.in_(
            select(Channel.id).where(Channel.project_id == project_id))))
        for table in (Schedule, Channel, Case, FindingRecord, Suite, Environment, ApiContract,
                      Requirement, SourceSnapshot, NavMove, NavPlace, ProductFact):
            session.execute(delete(table).where(table.project_id == project_id))
        for table in (WorkflowCase, WorkflowRecord, Approval, Dispatch, Event, RunInput, Recording):
            session.execute(delete(table).where(table.run_id.in_(run_ids)))
        session.execute(delete(Run).where(Run.project_id == project_id))
        session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.project_id == project_id))
        session.delete(project)
    return len(run_ids)
