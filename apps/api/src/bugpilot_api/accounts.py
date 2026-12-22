"""Signing in, the own account, and the people of this installation."""
from datetime import datetime
from typing import Annotated

from bugpilot_core import accounts
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import Credential, User
from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bugpilot_api import main as api
from bugpilot_api.main import Auth, Operator
from bugpilot_api.views import MeView, SetupState, SignedIn, ToolToken, UserView

router = APIRouter()
# Wrong passwords for one address in a minute, and attempts of everybody together.
ATTEMPTS, ALL_ATTEMPTS = 10, 120

Password = Annotated[str, Field(min_length=1, max_length=accounts.LONGEST_PASSWORD)]


class Address(StrictModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def complete(cls, value: str) -> str:
        return accounts.clean_email(value)


class PasswordSignIn(StrictModel):
    # Not checked for its form: a wrong address gets the same answer as a wrong password.
    email: str = Field(max_length=254)
    password: Password


class NewAccount(Address):
    name: str = Field(min_length=1, max_length=100)
    password: Password


class LinkInput(StrictModel):
    code: str = Field(min_length=20, max_length=100)
    password: Password


class PersonInput(Address):
    name: str = Field(min_length=1, max_length=100)


class ProfileInput(PersonInput):
    password: Password


class PasswordChange(StrictModel):
    current: Password
    password: Password


class ToolTokenInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int = Field(default=90, ge=1, le=365)


class NewToolToken(ToolToken):
    # Shown once. Only its hash is stored.
    token: str


class PasswordLink(StrictModel):
    id: str
    name: str
    # Goes behind /set-password# in the address. Shown once, and works once.
    code: str
    expires_at: datetime


def in_person(who: Auth) -> api.Principal:
    """A token of a tool may work with projects, but not change who can sign in."""
    if who.kind != "session":
        raise HTTPException(403, "Sign in to the dashboard to change this")
    return who


InPerson = Annotated[api.Principal, Depends(in_person)]


def operator_in_person(who: Operator) -> api.Principal:
    return in_person(who)


OperatorInPerson = Annotated[api.Principal, Depends(operator_in_person)]


def slow_down(key: str) -> None:
    """Counts an attempt. The limit for everybody keeps guesses at many addresses slow."""
    if not (api.limiter.allow("sign-in", ALL_ATTEMPTS)
            and api.limiter.allow(f"sign-in:{key}", ATTEMPTS)):
        raise HTTPException(429, "Too many attempts. Wait a minute, then try again",
                            headers={"Retry-After": "60"})


def refused(exc: ValueError) -> HTTPException:
    return HTTPException(422, str(exc))


def taken(exc: IntegrityError) -> HTTPException:
    return HTTPException(409, "Someone already uses this name or email address")


def me_view(user: User) -> dict:
    return {"id": None if user.id == accounts.OPERATOR else user.id, "name": user.name,
            "email": user.email, "operator": user.id == accounts.OPERATOR}


def let_in(session: Session, user: User) -> dict:
    token, row = accounts.issue(session, user.id, "session", accounts.SESSION_DAYS)
    return {"token": token, "expires_at": row.expires_at, "me": me_view(user)}


# Before anybody is signed in

@router.get("/setup", response_model=SetupState)
def setup_state():
    """The dashboard asks this first, to know whether the operator has an account yet."""
    with api.store.session() as session:
        return {"needed": not accounts.is_set_up(session)}


@router.post("/setup", response_model=SignedIn, status_code=201)
def set_up(body: NewAccount):
    """Make the account of the operator. This works once, and only in a local installation."""
    slow_down("setup")
    if not api.settings.trusted_local_mode:
        raise HTTPException(403, "Make the first account on the server, with "
                                 "infrastructure/scripts/account.py")
    try:
        with api.store.session.begin() as session:
            if accounts.is_set_up(session):
                raise HTTPException(409, "BugPilot is already set up. Sign in")
            user = accounts.create_operator(session, body.name, body.email, body.password)
            result = let_in(session, user)
    except ValueError as exc:
        raise refused(exc) from exc
    except IntegrityError as exc:
        raise taken(exc) from exc
    api.store.audit(accounts.OPERATOR, "user.set_up", accounts.OPERATOR)
    return result


@router.post("/sign-in", response_model=SignedIn)
def sign_in(body: PasswordSignIn):
    email = body.email.strip().lower()
    slow_down(email)
    with api.store.session() as session:
        user = session.scalar(select(User).where(User.email == email, User.active))
    # Outside of the transaction, because it takes a moment on purpose.
    if not accounts.password_matches(body.password, user.password_hash if user else None) or not user:
        raise HTTPException(401, "The email address or the password is wrong")
    with api.store.session.begin() as session:
        result = let_in(session, user)
    api.store.audit(user.id, "user.sign_in", user.id)
    return result


@router.post("/password", response_model=SignedIn)
def choose_password(body: LinkInput):
    """Set the password with a one-time link, for a new account or after forgetting it."""
    slow_down("link")
    try:
        with api.store.session.begin() as session:
            found = accounts.holder(session, body.code, "link")
            # Locked, so that the link cannot be used twice at the same moment.
            row = found and session.get(Credential, found[1].id, with_for_update=True)
            if not found or not row:
                raise HTTPException(404, "This link was used, replaced or has expired")
            user = found[0]
            if not user.email:
                raise HTTPException(409, "This account has no email address yet")
            accounts.set_password(session, user, body.password)
            result = let_in(session, user)
    except ValueError as exc:
        raise refused(exc) from exc
    api.store.audit(user.id, "user.set_password", user.id)
    return result


# The own account

@router.get("/me", response_model=MeView)
def me(who: Auth):
    with api.store.session() as session:
        user = session.get(User, who.account)
        assert user
        return me_view(user)


@router.post("/sign-out")
def sign_out(who: Auth):
    with api.store.session.begin() as session:
        row = session.get(Credential, who.credential)
        if row and row.kind == "session":
            session.delete(row)
    api.store.audit(who.actor, "user.sign_out", who.actor)
    return {"status": "signed_out"}


def confirmed(session: Session, who: api.Principal, password: str) -> User:
    slow_down(who.account)
    user = session.get(User, who.account)
    assert user
    if not accounts.password_matches(password, user.password_hash):
        raise HTTPException(422, "The current password is wrong")
    return user


@router.patch("/me", response_model=MeView)
def update_me(body: ProfileInput, who: InPerson):
    try:
        with api.store.session.begin() as session:
            user = confirmed(session, who, body.password)
            user.name, user.email = body.name.strip(), body.email
            session.flush()
            result = me_view(user)
    except IntegrityError as exc:
        raise taken(exc) from exc
    api.store.audit(who.actor, "user.update", who.actor)
    return result


@router.post("/me/password")
def change_password(body: PasswordChange, who: InPerson):
    """Everybody else who is signed in to this account has to sign in again."""
    try:
        with api.store.session.begin() as session:
            user = confirmed(session, who, body.current)
            accounts.set_password(session, user, body.password, keep=who.credential)
    except ValueError as exc:
        raise refused(exc) from exc
    api.store.audit(who.actor, "user.change_password", who.actor)
    return {"status": "changed"}


@router.get("/me/tokens", response_model=list[ToolToken])
def tool_tokens(who: Auth):
    with api.store.session() as session:
        rows = session.scalars(select(Credential).where(
            Credential.user_id == who.account, Credential.kind == "tool")
            .order_by(Credential.created_at.desc()))
        return [{name: getattr(row, name) for name in ToolToken.model_fields} for row in rows]


@router.post("/me/tokens", response_model=NewToolToken, status_code=201)
def create_tool_token(body: ToolTokenInput, who: InPerson):
    """For the command line, CI and coding agents, which cannot type a password."""
    with api.store.session.begin() as session:
        token, row = accounts.issue(
            session, who.account, "tool", body.expires_in_days, body.name.strip())
        result = {name: getattr(row, name) for name in ToolToken.model_fields} | {"token": token}
    api.store.audit(who.actor, "user.create_token", result["id"])
    return result


@router.delete("/me/tokens/{token_id}")
def delete_tool_token(token_id: str, who: InPerson):
    with api.store.session.begin() as session:
        row = session.get(Credential, token_id)
        if row is None or row.user_id != who.account or row.kind != "tool":
            raise HTTPException(404, "Token not found")
        session.delete(row)
    api.store.audit(who.actor, "user.delete_token", token_id)
    return {"status": "deleted"}


# People

def person(session: Session, user_id: str) -> User:
    user = session.get(User, user_id)
    if user is None or user.id == accounts.OPERATOR:
        raise HTTPException(404, "Person not found")
    return user


def password_link(session: Session, user: User) -> dict:
    accounts.revoke(session, user.id, "link")
    code, row = accounts.issue(session, user.id, "link", accounts.LINK_DAYS)
    return {"id": user.id, "name": user.name, "code": code, "expires_at": row.expires_at}


@router.get("/users", response_model=list[UserView])
def users(_: Operator):
    with api.store.session() as session:
        return [{"id": user.id, "name": user.name, "email": user.email, "active": user.active,
                 "has_password": user.password_hash is not None, "created_at": user.created_at}
                for user in session.scalars(select(User).where(User.id != accounts.OPERATOR)
                                            .order_by(User.created_at))]


@router.post("/users", response_model=PasswordLink, status_code=201)
def create_user(body: PersonInput, who: OperatorInPerson):
    """Add a person. They choose their password with the link, so nobody else ever knows it."""
    try:
        with api.store.session.begin() as session:
            user = User(name=body.name.strip(), email=body.email)
            session.add(user)
            session.flush()
            result = password_link(session, user)
    except IntegrityError as exc:
        raise taken(exc) from exc
    api.store.audit(who.actor, "user.create", result["id"])
    return result


@router.post("/users/{user_id}/password-link", response_model=PasswordLink)
def renew_link(user_id: str, who: OperatorInPerson, body: Address | None = None):
    """A new link for somebody who forgot the password. The old password works until it is used."""
    try:
        with api.store.session.begin() as session:
            user = person(session, user_id)
            if not user.active:
                raise HTTPException(404, "This person was removed")
            if body:
                user.email = body.email
            if not user.email:
                raise HTTPException(422, "Enter the email address of this person")
            session.flush()
            result = password_link(session, user)
    except IntegrityError as exc:
        raise taken(exc) from exc
    api.store.audit(who.actor, "user.password_link", user_id)
    return result


@router.delete("/users/{user_id}")
def deactivate_user(user_id: str, who: OperatorInPerson):
    """Takes effect with the next request. Projects and run history are kept."""
    with api.store.session.begin() as session:
        user = person(session, user_id)
        user.active = False
        accounts.revoke(session, user.id, "session", "tool", "link")
    api.store.audit(who.actor, "user.deactivate", user_id)
    return {"status": "deactivated"}


def new_member(session: Session, name: str, email: str, password: str) -> User:
    """An account for somebody who was invited to a workspace."""
    if not name.strip():
        raise HTTPException(422, "Enter your name")
    try:
        address = accounts.clean_email(email)
        if session.scalar(select(func.count()).select_from(User).where(User.email == address)):
            raise HTTPException(409, "Someone already uses this name or email address")
        user = User(name=name.strip(), email=address)
        session.add(user)
        session.flush()
        accounts.set_password(session, user, password)
    except ValueError as exc:
        raise refused(exc) from exc
    return user
