"""Workspaces, their members and invitations, and the audit log."""
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from bugpilot_core import access
from bugpilot_core.access import Role
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    AuditLog,
    Invitation,
    Membership,
    Project,
    User,
    Workspace,
    now,
)
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth

router = APIRouter()


class WorkspaceView(StrictModel):
    id: str
    name: str
    role: Role
    members: int
    projects: int
    max_active_runs: int
    # Null means no limit of its own. The limit for each run always applies.
    monthly_ai_usd: float | None
    spent_this_month_usd: float
    created_at: datetime


class WorkspaceInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)


class WorkspaceUpdate(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    # Only the operator, who pays for the installation, may change the limits.
    max_active_runs: int | None = Field(default=None, ge=1, le=100)
    monthly_ai_usd: float | None = Field(default=None, ge=0, le=100_000)


class MemberView(StrictModel):
    user_id: str
    name: str
    role: Role
    active: bool
    created_at: datetime


class RoleInput(StrictModel):
    role: Role


class InvitationInput(StrictModel):
    role: Role = "viewer"
    # For whom it is, so that the list of open invitations can be understood.
    note: str = Field(default="", max_length=200)
    expires_in_days: int = Field(default=7, ge=1, le=30)


class InvitationView(StrictModel):
    id: str
    role: Role
    note: str
    expires_at: datetime
    created_at: datetime


class NewInvitation(InvitationView):
    # Shown once. Only its hash is stored.
    code: str


class JoinInput(StrictModel):
    code: str = Field(min_length=20, max_length=100)
    # Needed when the person has no account yet.
    name: str = Field(default="", max_length=100)


class Joined(StrictModel):
    workspace_id: str
    workspace_name: str
    role: Role
    # A new account gets its access token here, once.
    token: str | None
    token_expires_at: datetime | None


def own_role(session: Session, who: api.Principal, workspace_id: str, manage: bool = True) -> str:
    """The role of the caller. Other people's workspaces are reported as missing."""
    role = access.member_role(session, who.id, workspace_id)
    if role is None or session.get(Workspace, workspace_id) is None:
        raise HTTPException(404, "Workspace not found")
    if manage and "manage" not in access.GRANTS[role]:
        raise HTTPException(403, f"Your role here is {access.NAMES[role]}. Only administrators and "
                                 "owners can manage the workspace")
    access.audited.set((None, workspace_id))
    return role


def view(session: Session, workspace: Workspace, role: str) -> dict:
    def count(table) -> int:
        return session.scalar(select(func.count()).select_from(table).where(
            table.workspace_id == workspace.id)) or 0

    return {
        "id": workspace.id, "name": workspace.name, "role": role, "members": count(Membership),
        "projects": count(Project), "max_active_runs": workspace.max_active_runs,
        "monthly_ai_usd": workspace.monthly_ai_usd,
        "spent_this_month_usd": round(access.spent_this_month(session, workspace.id), 4),
        "created_at": workspace.created_at,
    }


@router.get("/workspaces", response_model=list[WorkspaceView])
def workspaces(who: Auth):
    with api.store.session() as session:
        rows = session.scalars(select(Workspace).order_by(Workspace.name))
        return [view(session, row, role) for row in rows
                if (role := access.member_role(session, who.id, row.id))]


@router.post("/workspaces", response_model=WorkspaceView, status_code=201)
def create_workspace(body: WorkspaceInput, who: Auth):
    with api.store.session.begin() as session:
        workspace = Workspace(name=body.name.strip(),
                              max_active_runs=api.settings.max_active_runs_per_user)
        session.add(workspace)
        session.flush()
        if who.id:
            session.add(Membership(workspace_id=workspace.id, user_id=who.id, role="owner"))
            session.flush()
        result = view(session, workspace, "owner")
    access.audited.set((None, result["id"]))
    api.store.audit(who.actor, "workspace.create", result["id"])
    return result


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceView)
def update_workspace(workspace_id: str, body: WorkspaceUpdate, who: Auth):
    changes = body.model_dump(exclude_unset=True)
    if {"max_active_runs", "monthly_ai_usd"} & set(changes) and not who.operator:
        raise HTTPException(403, "Only the operator can change the limits")
    with api.store.session.begin() as session:
        role = own_role(session, who, workspace_id)
        workspace = session.get(Workspace, workspace_id, with_for_update=True)
        assert workspace
        for name, value in changes.items():
            # Null is a real value only for the AI limit.
            if value is not None or name == "monthly_ai_usd":
                setattr(workspace, name, value)
        session.flush()
        result = view(session, workspace, role)
    api.store.audit(who.actor, "workspace.update", workspace_id)
    return result


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str, who: Auth):
    with api.store.session.begin() as session:
        if own_role(session, who, workspace_id) != "owner":
            raise HTTPException(403, "Only an owner can delete the workspace")
        session.get(Workspace, workspace_id, with_for_update=True)
        if session.scalar(select(Project.id).where(Project.workspace_id == workspace_id).limit(1)):
            raise HTTPException(409, "Move or delete the projects of this workspace first")
        for table in (Membership, Invitation):
            session.execute(delete(table).where(table.workspace_id == workspace_id))
        session.execute(delete(Workspace).where(Workspace.id == workspace_id))
    api.store.audit(who.actor, "workspace.delete", workspace_id)
    return {"status": "deleted"}


# Members

@router.get("/workspaces/{workspace_id}/members", response_model=list[MemberView])
def members(workspace_id: str, who: Auth):
    with api.store.session() as session:
        own_role(session, who, workspace_id, manage=False)
        rows = session.execute(select(Membership, User).join(User).where(
            Membership.workspace_id == workspace_id).order_by(User.name))
        return [{"user_id": user.id, "name": user.name, "role": row.role, "active": user.active,
                 "created_at": row.created_at} for row, user in rows]


def change_member(
    session: Session, who: api.Principal, workspace_id: str, user_id: str, wanted: str | None,
) -> Membership:
    leaving = wanted is None and user_id == who.id
    role = own_role(session, who, workspace_id, manage=not leaving)
    # Locked, so that two owners cannot remove each other at the same moment.
    session.get(Workspace, workspace_id, with_for_update=True)
    row = session.get(Membership, (workspace_id, user_id))
    if row is None:
        raise HTTPException(404, "Member not found")
    if not leaving and not access.may_assign(role, row.role, wanted):
        raise HTTPException(403, "Only an owner can add, change or remove owners")
    if row.role == "owner" and wanted != "owner":
        others = session.scalar(select(func.count()).select_from(Membership).join(User).where(
            Membership.workspace_id == workspace_id, Membership.role == "owner",
            Membership.user_id != user_id, User.active))
        if not others:
            raise HTTPException(409, "A workspace needs an owner. Make someone else an owner first")
    return row


@router.patch("/workspaces/{workspace_id}/members/{user_id}")
def update_member(workspace_id: str, user_id: str, body: RoleInput, who: Auth):
    with api.store.session.begin() as session:
        change_member(session, who, workspace_id, user_id, body.role).role = body.role
    api.store.audit(who.actor, f"member.make_{body.role}", user_id)
    return {"status": "updated"}


@router.delete("/workspaces/{workspace_id}/members/{user_id}")
def remove_member(workspace_id: str, user_id: str, who: Auth):
    """Remove someone, or leave when it is your own id. Takes effect with the next request."""
    with api.store.session.begin() as session:
        session.delete(change_member(session, who, workspace_id, user_id, None))
    api.store.audit(who.actor, "member.remove", user_id)
    return {"status": "removed"}


# Invitations

@router.get("/workspaces/{workspace_id}/invitations", response_model=list[InvitationView])
def invitations(workspace_id: str, who: Auth):
    """Open ones only."""
    with api.store.session() as session:
        own_role(session, who, workspace_id)
        rows = session.scalars(select(Invitation).where(
            Invitation.workspace_id == workspace_id, Invitation.accepted_by.is_(None),
            Invitation.expires_at > now()).order_by(Invitation.created_at.desc()))
        return [{name: getattr(row, name) for name in InvitationView.model_fields} for row in rows]


@router.post("/workspaces/{workspace_id}/invitations", response_model=NewInvitation,
             status_code=201)
def invite(workspace_id: str, body: InvitationInput, who: Auth):
    """Make a code that one person can use once."""
    code = secrets.token_urlsafe(32)
    with api.store.session.begin() as session:
        role = own_role(session, who, workspace_id)
        if not access.may_assign(role, None, body.role):
            raise HTTPException(403, "Only an owner can invite owners")
        row = Invitation(
            workspace_id=workspace_id, role=body.role, note=body.note.strip(),
            code_hash=api.token_hash(code), invited_by=who.actor,
            expires_at=datetime.now(UTC) + timedelta(days=body.expires_in_days))
        session.add(row)
        session.flush()
        result = {name: getattr(row, name) for name in InvitationView.model_fields}
    api.store.audit(who.actor, f"member.invite_{body.role}", result["id"])
    return {**result, "code": code}


@router.delete("/workspaces/{workspace_id}/invitations/{invitation_id}")
def withdraw_invitation(workspace_id: str, invitation_id: str, who: Auth):
    with api.store.session.begin() as session:
        own_role(session, who, workspace_id)
        row = session.get(Invitation, invitation_id)
        if row is None or row.workspace_id != workspace_id or row.accepted_by:
            raise HTTPException(404, "Invitation not found")
        session.delete(row)
    api.store.audit(who.actor, "member.withdraw_invitation", invitation_id)
    return {"status": "withdrawn"}


@router.post("/join", response_model=Joined, status_code=201)
def join(
    body: JoinInput, request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(api.bearer)] = None,
):
    """Accept an invitation, with an existing account or with a new one."""
    who = api.authorize(request, credentials) if credentials else None
    if who and who.operator:
        raise HTTPException(409, "You are the operator and can already open every workspace")
    # Codes carry 256 random bits. The limit only keeps the database from being flooded.
    if who is None and not api.limiter.allow("join", 60):
        raise HTTPException(429, "Too many attempts. Wait a minute, then try again")
    token = expires_at = None
    try:
        with api.store.session.begin() as session:
            row = session.scalar(select(Invitation).where(
                Invitation.code_hash == api.token_hash(body.code)).with_for_update())
            if row is None or row.accepted_by or row.expires_at.replace(
                    tzinfo=row.expires_at.tzinfo or UTC) <= datetime.now(UTC):
                raise HTTPException(404, "This invitation was used, withdrawn or has expired")
            if who is None or who.id is None:
                if not body.name.strip():
                    raise HTTPException(422, "Enter your name")
                token, expires_at = api.new_token(api.TokenInput())
                user = User(name=body.name.strip(), token_hash=api.token_hash(token),
                            token_expires_at=expires_at)
                session.add(user)
                session.flush()
                user_id = user.id
            else:
                user_id = who.id
            if session.get(Membership, (row.workspace_id, user_id)):
                raise HTTPException(409, "You are already a member of this workspace")
            session.add(Membership(workspace_id=row.workspace_id, user_id=user_id, role=row.role))
            row.accepted_by = user_id
            workspace = session.get(Workspace, row.workspace_id)
            assert workspace
            result = {"workspace_id": workspace.id, "workspace_name": workspace.name,
                      "role": row.role, "token": token, "token_expires_at": expires_at}
    except IntegrityError as exc:
        raise HTTPException(409, "Someone else already uses this name") from exc
    access.audited.set((None, result["workspace_id"]))
    api.store.audit(user_id, "member.join", result["workspace_id"])
    return result


# Audit log

class AuditEntry(StrictModel):
    id: int
    actor: str
    actor_name: str
    action: str
    resource: str
    project_id: str | None
    # Empty when the project was deleted.
    project_name: str
    created_at: datetime


@router.get("/audit-log", response_model=list[AuditEntry])
def audit_log(
    who: Auth, workspace_id: str | None = None, project_id: str | None = None,
    actor: Annotated[str | None, Query(max_length=36)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None, before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    """Newest first. Continue with the last `id` as `before`.

    Administrators of a workspace read the entries of their workspace, the operator reads all.
    """
    query = (select(AuditLog, User.name, Project.name)
             .outerjoin(User, AuditLog.actor == User.id)
             .outerjoin(Project, AuditLog.project_id == Project.id)
             .order_by(AuditLog.id.desc()).limit(limit))
    with api.store.session() as session:
        if workspace_id:
            own_role(session, who, workspace_id)
            query = query.where(AuditLog.workspace_id == workspace_id)
        elif not who.operator:
            raise HTTPException(403, "Choose a workspace that you manage")
        if project_id:
            query = query.where(AuditLog.project_id == project_id)
        if actor:
            query = query.where(AuditLog.actor == actor)
        if before:
            query = query.where(AuditLog.id < before)
        if q:
            # The log stores "member.make_owner". People search for "owner" or "member make".
            words = q.strip().lower().replace(" ", "%")
            query = query.where(or_(*(func.lower(column).like(f"%{words}%") for column in (
                AuditLog.action, AuditLog.resource, User.name, Project.name))))
        return [{
            "id": row.id, "actor": row.actor, "action": row.action, "resource": row.resource,
            "actor_name": name or ("Operator" if row.actor == "operator" else row.actor),
            "project_id": row.project_id, "project_name": project or "",
            "created_at": row.created_at,
        } for row, name, project in session.execute(query)]
