"""Who may do what.

A project belongs to one person or to a workspace. In a workspace, the role of a member decides. The
API asks here for every request, so hiding a button in the dashboard is never the protection.
"""
from contextvars import ContextVar
from datetime import datetime
from typing import Literal

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from bugpilot_core.database import AiUsage, Membership, Project, Run, Workspace, now
from bugpilot_core.lifecycle import STREAMING

Role = Literal["viewer", "developer", "qa", "administrator", "owner"]
Permission = Literal["view", "run", "write", "approve", "configure", "manage"]

ROLES = ("viewer", "developer", "qa", "administrator", "owner")
GRANTS: dict[str, frozenset[str]] = {
    "viewer": frozenset({"view"}),
    # Writes tests and requirements, but somebody else has to approve them.
    "developer": frozenset({"view", "run", "write"}),
    "qa": frozenset({"view", "run", "write", "approve"}),
    "administrator": frozenset({"view", "run", "write", "approve", "configure", "manage"}),
    # An owner differs from an administrator only inside the workspace: see may_assign.
    "owner": frozenset({"view", "run", "write", "approve", "configure", "manage"}),
}
NAMES = {"viewer": "Viewer", "developer": "Developer", "qa": "QA engineer",
         "administrator": "Administrator", "owner": "Owner"}

# What each changing API function needs. One that is missing here needs the strictest permission.
NEEDS: dict[str, Permission] = {
    **dict.fromkeys((
        "create_run", "cancel", "pause", "resume", "run_tests", "verify_finding", "run_schedule",
        "start_journey", "run_again", "answer_input", "use_browser",
    ), "run"),
    **dict.fromkeys((
        "add_knowledge", "delete_knowledge", "import_document", "delete_document",
        "create_requirement", "update_requirement", "delete_requirement", "analyse_archive",
        "analyse_repository", "delete_source", "edit_map", "propose_tests", "suggest_tests",
        "add_case", "update_case", "restore_version", "save_finding_test", "add_contract",
        "generate_contract_tests", "delete_contract", "add_suite", "update_suite", "delete_suite",
        "review_finding", "update_finding", "create_issue_proposal", "comment_finding",
        "save_fix_prompt",
        "forget_navigation", "add_fact", "correct_fact", "delete_fact",
    ), "write"),
    **dict.fromkeys((
        "delete_case", "reset_pictures", "decide", "review_requirements",
        "start_evaluation", "cancel_evaluation",
    ), "approve"),
    **dict.fromkeys((
        "rename_project", "add_session", "remove_session", "add_environment", "update_environment",
        "delete_environment", "add_schedule", "update_schedule", "delete_schedule", "add_channel",
        "update_channel", "delete_channel", "test_channel",
    ), "configure"),
    **dict.fromkeys(("remove_project", "move_project"), "manage"),
}

# The project and workspace of the current request, so that the audit log can be filtered by them.
audited: ContextVar[tuple[str | None, str | None]] = ContextVar("audited", default=(None, None))


def needed(function: str, method: str) -> Permission:
    return "view" if method in {"GET", "HEAD"} else NEEDS.get(function, "manage")


def member_role(session: Session, user_id: str | None, workspace_id: str) -> str | None:
    """No user id means the operator, who may do everything."""
    if user_id is None:
        return "owner"
    return session.scalar(select(Membership.role).where(
        Membership.workspace_id == workspace_id, Membership.user_id == user_id))


def project_role(session: Session, user_id: str | None, project: Project) -> str | None:
    """None when this person must not even learn that the project exists."""
    if project.workspace_id:
        return member_role(session, user_id, project.workspace_id)
    return "owner" if user_id is None or project.owner_id == user_id else None


def visible(user_id: str | None) -> ColumnElement[bool]:
    """Condition for queries that contain Project."""
    if user_id is None:
        return true()
    return or_(
        and_(Project.workspace_id.is_(None), Project.owner_id == user_id),
        Project.workspace_id.in_(
            select(Membership.workspace_id).where(Membership.user_id == user_id)),
    )


def may_assign(own: str, current: str | None, wanted: str | None) -> bool:
    """Administrators manage everybody except owners, and cannot make owners."""
    if own == "owner":
        return True
    return own == "administrator" and "owner" not in (current, wanted)


def month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def spent_this_month(session: Session, workspace_id: str) -> float:
    """AI costs since the first of the month in UTC. Active runs count with their whole limit."""
    since = month_start(now())
    runs = select(Run).join(Project).where(
        Project.workspace_id == workspace_id, Run.created_at >= since).subquery()
    finished = session.scalar(
        select(func.sum(runs.c.summary["estimated_cost_usd"].as_float()))
        .where(runs.c.status.not_in(STREAMING))) or 0
    reserved = session.scalar(
        select(func.sum(runs.c.request["budget"]["max_cost_usd"].as_float())).where(
            runs.c.status.in_(STREAMING),
            or_(runs.c.request["authorize_synthetic_submissions"].as_boolean(),
                runs.c.request["kind"].as_string() == "journey"))) or 0
    drafts = session.scalar(select(func.sum(AiUsage.cost_usd)).where(
        AiUsage.workspace_id == workspace_id, AiUsage.created_at >= since)) or 0
    return float(finished) + float(reserved) + float(drafts)


def check_spending(session: Session, project: Project, extra: float) -> None:
    if not project.workspace_id:
        return
    # Locked, so that two requests cannot both use the last of the budget.
    workspace = session.get(Workspace, project.workspace_id, with_for_update=True)
    if workspace is None or workspace.monthly_ai_usd is None:
        return
    spent = spent_this_month(session, workspace.id)
    if spent + extra > workspace.monthly_ai_usd + 1e-9:
        raise ValueError(
            f"This would pass the monthly AI limit of the workspace {workspace.name}: "
            f"${spent:.2f} of ${workspace.monthly_ai_usd:.2f} is used")
