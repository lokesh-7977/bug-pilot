import os
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest
from bugpilot_api import main
from bugpilot_core import accounts
from bugpilot_core.database import Credential, Store, User
from langgraph.checkpoint.postgres import PostgresSaver
from sqlalchemy import create_engine, text

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(".cache/browsers").resolve()))


@pytest.fixture(autouse=True)
def own_rate_limit(monkeypatch):
    """The API counts requests for a minute. Tests that ran before must not use up the limit."""
    monkeypatch.setattr(main, "limiter", main.RateLimiter())


@pytest.fixture(autouse=True)
def quick_passwords(monkeypatch):
    """Hashing takes time and memory on purpose. test_accounts checks the real costs once."""
    monkeypatch.setattr(accounts, "MEMORY_KIB", 8)


def add_operator(store: Store, token: str = "x" * 32, kind: str = "session") -> str:
    """The account of the operator, signed in with this token. Hashing a password takes a moment."""
    with store.session.begin() as session:
        if session.get(User, accounts.OPERATOR) is None:
            session.add(User(id=accounts.OPERATOR, name="Olivia", email="olivia@example.com"))
            session.flush()
        session.add(Credential(user_id=accounts.OPERATOR, kind=kind,
                               secret_hash=accounts.secret_hash(token),
                               expires_at=datetime.now(UTC) + timedelta(days=1)))
    return token


@pytest.fixture
def database_url(tmp_path):
    """PostgreSQL when it is available, because SQLite accepts queries that PostgreSQL refuses."""
    server = os.getenv("BUGPILOT_TEST_DATABASE_URL")
    if not server:
        yield f"sqlite:///{tmp_path / 'test.db'}"
        return
    schema = f"test_{uuid4().hex}"
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    url = f"{server}?options=-csearch_path%3D{schema}"
    # The migration creates these tables too. Deleting a project needs them.
    with PostgresSaver.from_conn_string(url.replace("+psycopg", "")) as saver:
        saver.setup()
    yield url
    with engine.connect() as connection:
        connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
    engine.dispose()


@pytest.fixture(scope="session")
def fixture_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            fixed = self.path.startswith("/fixed")
            body = f"""<!doctype html><html lang="en"><title>Unfamiliar form</title>
            <form novalidate><label>Display name<input name="alias" required></label>
            <label>Contact email<input type="email" name="contact" required></label>
            <label>Access phrase<input name="phrase" type="password" minlength="8" required></label>
            <button>Join the club</button></form><p role="status"></p><p role="alert"></p>
            <script>document.querySelector('form').onsubmit = e => {{
              e.preventDefault();
              document.querySelector('[role=status]').textContent = '';
              document.querySelector('[role=alert]').textContent = '';
              const values = Array.from(e.target.querySelectorAll('input'));
              if (values.some(x => !x.value) || ({str(fixed).lower()} && !e.target.checkValidity())) {{
                document.querySelector('[role=alert]').textContent = 'Please correct your inputs';
              }} else {{document.querySelector('[role=status]').textContent = 'Registration accepted';}}
            }}</script></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
