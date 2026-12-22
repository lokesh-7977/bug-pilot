"""Who can sign in.

People use an email address and a password. A sign-in, a token for a tool and a one-time link are
random values of which only a hash is stored, so a copy of the database opens nothing.
"""
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from functools import cache
from threading import BoundedSemaphore
from typing import Literal

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from bugpilot_core.database import Credential, User

Kind = Literal["session", "tool", "link"]
# The person who runs the installation. A fixed id, so that there can only be one.
OPERATOR = "operator"
SESSION_DAYS, LINK_DAYS = 7, 3
SHORTEST_PASSWORD, LONGEST_PASSWORD = 10, 200
# Argon2id with 46 MB, twice the rounds that OWASP asks for. About a tenth of a second.
MEMORY_KIB, ROUNDS = 47_104, 2
# So that many attempts at once cannot use up the memory of the API.
hashing = BoundedSemaphore(4)


def clean_email(text: str) -> str:
    email = text.strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@<>\"',;:]+@[^\s@<>\"',;:]+\.[^\s@<>\"',;:]+", email):
        raise ValueError("Enter a complete email address")
    return email


def check_password(password: str, *known: str) -> None:
    """Raise ValueError when it is too easy. Long is what counts, not special characters."""
    if len(password) < SHORTEST_PASSWORD:
        raise ValueError(f"Use at least {SHORTEST_PASSWORD} characters")
    if len(password) > LONGEST_PASSWORD:
        raise ValueError(f"Use at most {LONGEST_PASSWORD} characters")
    if len(set(password)) < 5 or password.lower() in {item.lower() for item in known}:
        raise ValueError("This password is too easy to guess")


def hash_password(password: str) -> str:
    with hashing:
        # The result names its own costs, so they can be raised later without locking anybody out.
        return Argon2id(salt=secrets.token_bytes(16), length=32, iterations=ROUNDS, lanes=1,
                        memory_cost=MEMORY_KIB).derive_phc_encoded(password.encode("utf-8"))


@cache
def _nobody() -> str:
    return hash_password(secrets.token_urlsafe(16))


def password_matches(password: str, stored: str | None) -> bool:
    """Takes as long for an unknown person, so the time tells nobody who has an account."""
    known = stored or _nobody()
    with hashing:
        try:
            Argon2id.verify_phc_encoded(password.encode("utf-8"), known)
        except InvalidKey:
            return False
    return stored is not None


def secret_hash(value: str) -> str:
    # The values carry 256 random bits, so a fast hash without salt is enough.
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def issue(session: Session, user_id: str, kind: Kind, days: int, name: str = "") -> tuple[str, Credential]:
    """A new way in. The first value is shown once and cannot be read again."""
    value = "bp_" + secrets.token_urlsafe(32)
    row = Credential(user_id=user_id, kind=kind, name=name, secret_hash=secret_hash(value),
                     expires_at=datetime.now(UTC) + timedelta(days=days))
    session.add(row)
    session.flush()
    return value, row


def holder(session: Session, value: str, *kinds: Kind) -> tuple[User, Credential] | None:
    """The active person that this value belongs to, if it is still good."""
    found = session.execute(select(User, Credential).join(Credential).where(
        Credential.secret_hash == secret_hash(value), Credential.kind.in_(kinds), User.active,
        or_(Credential.expires_at.is_(None), Credential.expires_at > datetime.now(UTC)),
    )).first()
    return (found[0], found[1]) if found else None


def revoke(session: Session, user_id: str, *kinds: Kind, keep: str | None = None) -> None:
    query = delete(Credential).where(Credential.user_id == user_id, Credential.kind.in_(kinds))
    session.execute(query.where(Credential.id != keep) if keep else query)


def set_password(session: Session, user: User, password: str, keep: str | None = None) -> None:
    """Every other sign-in ends, because a new password often means that somebody knew the old one."""
    check_password(password, user.name, user.email or "")
    user.password_hash = hash_password(password)
    revoke(session, user.id, "session", "link", keep=keep)


def is_set_up(session: Session) -> bool:
    return session.scalar(select(User.id).where(User.id == OPERATOR)) is not None


def create_operator(session: Session, name: str, email: str, password: str) -> User:
    """Raises IntegrityError when there is one already, also when two people try at once."""
    user = User(id=OPERATOR, name=name.strip(), email=clean_email(email))
    session.add(user)
    session.flush()
    set_password(session, user, password)
    return user
