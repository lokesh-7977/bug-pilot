"""Check and queue a run. The API and the scheduler start runs in the same way."""
from sqlalchemy.orm import Session

from bugpilot_core import environments
from bugpilot_core.cases import SavedTestsRequest
from bugpilot_core.config import Settings
from bugpilot_core.contracts import RunRequest
from bugpilot_core.database import Dispatch, Project, Run
from bugpilot_core.journeys import JourneyRequest
from bugpilot_core.saved_tests import select_cases
from bugpilot_core.security import check_url
from bugpilot_core.sessions import load_storage_state


def queue(session: Session, request: SavedTestsRequest | RunRequest | JourneyRequest) -> Run:
    run = Run(project_id=request.project_id, request=request.model_dump(mode="json"),
              max_runtime_seconds=request.budget.max_seconds)
    session.add(run)
    session.flush()
    session.add(Dispatch(run_id=run.id, generation=0))
    return run


def start_tests(
    session: Session, settings: Settings, project: Project, request: SavedTestsRequest,
) -> Run:
    """Raises ValueError with a sentence for the person who asked, or LookupError."""
    if not select_cases(session, request):
        raise ValueError("There are no approved tests to run")
    where = environments.scope(session, settings, project, request.environment_id)
    for url in {where.base_url, where.api_url}:
        check_url(url, settings)
    if request.credential_reference:
        load_storage_state(settings, project.id, request.credential_reference, project.url)
    return queue(session, request)


def start_page_checks(
    session: Session, settings: Settings, project: Project, objective: str,
) -> Run:
    """Look at the pages without sending forms and without an AI model."""
    check_url(project.url, settings)
    return queue(session, RunRequest(project_id=project.id, objective=objective))


def start_journey(
    session: Session, settings: Settings, project: Project, request: JourneyRequest,
) -> Run:
    """Raises ValueError with a sentence for the person who asked, or LookupError."""
    if reason := settings.ai_blocked():
        raise ValueError(f"This needs an AI model. {reason}")
    where = environments.scope(session, settings, project, request.environment_id)
    check_url(where.base_url, settings)
    if request.allow_writes and not where.allow_writes:
        raise ValueError("This environment only allows tests that change nothing")
    if request.credential_reference:
        load_storage_state(settings, project.id, request.credential_reference, project.url)
    return queue(session, request)
