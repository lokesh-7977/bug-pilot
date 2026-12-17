"""What BugPilot remembers about the places of an application and the ways between them."""
from typing import Annotated

from bugpilot_core import navigation_store
from bugpilot_core.contracts import StrictModel
from bugpilot_core.navigation_store import NavigationView, StepView
from fastapi import APIRouter, Query

from bugpilot_api import main as api
from bugpilot_api.main import Auth

router = APIRouter()


class Forgotten(StrictModel):
    entries: int


@router.get("/projects/{project_id}/navigation", response_model=NavigationView)
def navigation(project_id: str, who: Auth):
    with api.store.session() as session:
        return navigation_store.view(session, api.owned_project(session, who, project_id))


@router.get("/projects/{project_id}/navigation/history", response_model=list[StepView])
def navigation_history(
    project_id: str, who: Auth, run_id: str | None = None, before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    """Newest first. Continue with the number before the dash of the last `id` as `before`."""
    with api.store.session() as session:
        project = api.owned_project(session, who, project_id)
        return navigation_store.history(session, project.id, run_id, before, limit)


@router.delete("/projects/{project_id}/navigation", response_model=Forgotten)
def forget_navigation(project_id: str, who: Auth):
    """The next run learns everything again. Reports and evidence stay."""
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        entries = navigation_store.forget(session, project.id)
    api.store.audit(who.actor, "navigation.forget", project_id)
    return {"entries": entries}
