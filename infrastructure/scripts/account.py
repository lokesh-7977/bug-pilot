"""Make a link to choose a password, on the server, when nobody can sign in to do it.

    docker compose exec api python infrastructure/scripts/account.py you@example.com
    docker compose exec api python infrastructure/scripts/account.py you@example.com --create "Your name"
"""
import argparse
import sys

from bugpilot_core import accounts
from bugpilot_core.config import Settings
from bugpilot_core.database import Store, User
from sqlalchemy import select


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("--create", metavar="NAME", help="make the first account, of the operator")
    asked = parser.parse_args()
    settings = Settings()
    store = Store(settings.database_url)
    try:
        email = accounts.clean_email(asked.email)
        with store.session.begin() as session:
            if asked.create:
                if accounts.is_set_up(session):
                    raise ValueError("BugPilot already has an operator")
                session.add(User(id=accounts.OPERATOR, name=asked.create.strip(), email=email))
                session.flush()
            user = session.scalar(select(User).where(User.email == email, User.active))
            if user is None:
                raise ValueError("Nobody who can sign in has this email address")
            accounts.revoke(session, user.id, "link")
            code, row = accounts.issue(session, user.id, "link", accounts.LINK_DAYS)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        store.engine.dispose()
    print(f"Open this link before {row.expires_at:%Y-%m-%d %H:%M} UTC. It works once:")
    print(f"{settings.web_origin}/set-password#{code}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
