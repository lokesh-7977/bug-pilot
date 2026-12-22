"""Tell other systems when a run ends. Messages wait in the database until they are delivered."""
import asyncio
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import httpx
import structlog
from cryptography.fernet import InvalidToken
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.config import Settings
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import (
    Channel,
    Delivery,
    FindingEvent,
    FindingRecord,
    Project,
    Run,
    Store,
)
from bugpilot_core.egress import Gate
from bugpilot_core.quality import Rules, judge
from bugpilot_core.security import PolicyError, SiteNotFound, origin
from bugpilot_core.sessions import state_cipher

MAX_ATTEMPTS = 6
LIMIT = 20


class ChannelInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["webhook", "slack"] = "webhook"
    # Null keeps the saved address. It is stored encrypted, because it often contains a key.
    url: str | None = Field(default=None, max_length=2048)
    # Signs every webhook message. Null keeps the saved one, an empty text removes it.
    secret: str | None = Field(default=None, max_length=200)
    when: Literal["always", "problems"] = "problems"
    enabled: bool = True


def save(
    session: Session, settings: Settings, project_id: str, body: ChannelInput,
    row: Channel | None = None,
) -> Channel:
    current = target(settings, row) if row else {"url": "", "secret": ""}
    url = current["url"] if body.url is None else body.url.strip()
    if not url:
        raise ValueError("Enter the address that receives the messages")
    origin(url)
    if urlsplit(url).scheme != "https" and not settings.trusted_local_mode:
        raise ValueError("Use an https address")
    secret = current["secret"] if body.secret is None else body.secret
    row = row or Channel(project_id=project_id)
    row.name, row.kind, row.when, row.enabled = body.name, body.kind, body.when, body.enabled
    row.host = urlsplit(url).hostname or ""
    row.signed = bool(secret) and body.kind == "webhook"
    row.target = state_cipher(settings).encrypt(
        json.dumps({"url": url, "secret": secret}).encode()).decode()
    session.add(row)
    session.flush()
    return row


def target(settings: Settings, row: Channel) -> dict[str, str]:
    try:
        return json.loads(state_cipher(settings).decrypt(row.target.encode()))
    except InvalidToken as exc:
        raise ValueError("The saved address cannot be read with the current encryption key") from exc


def announce(session: Session, run: Run) -> None:
    """Called in the transaction that ends a run, so that no message is lost or sent too early.

    A message that cannot be written must never keep the run from ending.
    """
    try:
        with session.begin_nested():
            _announce(session, run)
    except Exception as exc:
        structlog.get_logger().error(
            "notification_lost", run_id=run.id, error=type(exc).__name__)


def _announce(session: Session, run: Run) -> None:
    channels = list(session.scalars(select(Channel).where(
        Channel.project_id == run.project_id, Channel.enabled.is_(True))))
    if not channels:
        return
    session.flush()
    message = describe(session, run)
    trouble = message["gate"] != "passed" or message["new_findings"] or message["reopened_findings"]
    for channel in channels:
        if trouble or channel.when == "always":
            session.add(Delivery(channel_id=channel.id, run_id=run.id, payload=message))


def describe(session: Session, run: Run) -> dict:
    project = session.get(Project, run.project_id)
    verdict = judge(session, run, Rules())

    def seen(*wanted) -> list[dict]:
        events = select(FindingEvent.finding_id).where(FindingEvent.run_id == run.id, *wanted)
        rows = session.scalars(
            select(FindingRecord).where(FindingRecord.id.in_(events)).limit(LIMIT))
        return [{"id": f.id, "title": f.title, "severity": f.severity, "status": f.status}
                for f in rows]

    return {
        "event": "run.finished", "run_id": run.id, "objective": run.request["objective"],
        "project_id": run.project_id, "project": project.name if project else "",
        "status": run.status, "gate": verdict.result, "reasons": verdict.reasons,
        "tests": run.summary.get("tests"),
        "new_findings": seen(FindingEvent.note == "First seen"),
        "reopened_findings": seen(FindingEvent.status == "reopened"),
    }


def slack_text(message: dict, link: str) -> str:
    def plain(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    result = {"passed": "passed", "failed": "found problems", "incomplete": "did not finish"}
    lines = [f"*{plain(message['project'])}*: {plain(message['objective'])} "
             f"{result[message['gate']]}. <{link}|Open the run>"]
    lines += [f"• {plain(reason)}" for reason in message["reasons"]]
    for title, key in (("New", "new_findings"), ("Came back", "reopened_findings")):
        lines += [f"• {title}: {plain(item['title'])} ({item['severity']})"
                  for item in message[key][:5]]
    return "\n".join(lines)


async def send(settings: Settings, row: Channel, message: dict, delivery_id: str) -> None:
    """Raises when the other side did not accept the message."""
    place = target(settings, row)
    link = f"{settings.web_origin.rstrip('/')}/runs/{message['run_id']}"
    body = ({"text": slack_text(message, link)} if row.kind == "slack"
            else {**message, "id": delivery_id, "url": link})
    data = json.dumps(body, ensure_ascii=False).encode()
    headers = {"Content-Type": "application/json", "User-Agent": "BugPilot"}
    if row.kind == "webhook" and place["secret"]:
        moment = str(int(time.time()))
        signature = hmac.new(place["secret"].encode(), f"{moment}.".encode() + data, hashlib.sha256)
        headers |= {"X-BugPilot-Timestamp": moment,
                    "X-BugPilot-Signature": f"sha256={signature.hexdigest()}"}
    # The same gate as the browser: it refuses BugPilot's own services and cloud metadata.
    gate = Gate(place["url"], settings)
    await gate.start()
    try:
        async with httpx.AsyncClient(
            proxy=gate.address, timeout=15, follow_redirects=False, trust_env=False,
        ) as client:
            response = await client.post(place["url"], content=data, headers=headers)
    finally:
        await gate.stop()
    if not response.is_success:
        raise httpx.HTTPStatusError(
            f"It answered {response.status_code}", request=response.request, response=response)


def deliver(store: Store, settings: Settings, limit: int = 10) -> int:
    """Send waiting messages. A receiver may get one twice and can tell by its id."""
    sent = 0
    for _ in range(limit):
        with store.session.begin() as session:
            item = session.scalar(
                select(Delivery).where(
                    Delivery.status == "pending", Delivery.available_at <= datetime.now(UTC))
                .order_by(Delivery.available_at).with_for_update(skip_locked=True).limit(1))
            if item is None:
                return sent
            row = session.get(Channel, item.channel_id)
            assert row
            item.attempts += 1
            try:
                asyncio.run(send(settings, row, item.payload, item.id))
            except (httpx.HTTPError, PolicyError, SiteNotFound, ValueError, OSError) as exc:
                # The text of a connection error can contain the address, which is secret.
                item.last_error = (str(exc) if isinstance(exc, httpx.HTTPStatusError | PolicyError)
                                   else f"It could not be reached ({type(exc).__name__})")[:300]
                if item.attempts >= MAX_ATTEMPTS:
                    item.status = "failed"
                item.available_at = datetime.now(UTC) + timedelta(seconds=30 * 4 ** item.attempts)
            else:
                item.status, item.last_error, sent = "sent", None, sent + 1
    return sent
