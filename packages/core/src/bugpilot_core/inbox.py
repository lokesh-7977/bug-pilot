"""One-time codes and confirmation links that belong to one test.

They come from a test mailbox, from an authenticator secret, or from a person. Only a message to the
exact address of this test, sent after the test began, is ever read. Nothing here avoids a second
factor: without one of these sources the test is blocked.
"""
import asyncio
import base64
import binascii
import hashlib
import hmac
import re
import struct
import time
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Protocol

import httpx

from bugpilot_core.cases import InboxInput
from bugpilot_core.config import Settings
from bugpilot_core.egress import Gate
from bugpilot_core.security import check_url, site

POLL_SECONDS = 1.0
# The clocks of the mail server and of this computer may differ a little.
CLOCK_SKEW = timedelta(seconds=5)
NEAR_WORD = re.compile(
    r"\b(?:code|otp|pin|passcode|password|token)\b[^0-9A-Za-z]{0,20}"
    r"(?:(?:is|for|to)\b\D{0,60}?)?(?<!\d)(\d{4,8})(?!\d)", re.I)
NUMBER = re.compile(r"(?<![\d.,/-])\d{4,8}(?![\d/-]|[.,]\d)")
LINK = re.compile(r"https?://[^\s\"'<>\])]+")
TAGS = re.compile(r"(?is)<(style|script|head)\b.*?</\1>|<[^>]+>")


class CodeMissing(ValueError):
    """Why there is no code. The test is blocked, not failed."""


class Mailbox(Protocol):
    async def newest(self, address: str, since: datetime) -> str | None:
        """The text of the newest message to this address, or None."""
        ...


class Mailpit:
    """The HTTP interface of Mailpit, a mail server for tests that delivers nothing."""

    def __init__(self, url: str, http: httpx.AsyncClient):
        self.url, self.http = url.rstrip("/"), http

    async def _get(self, path: str, **params: str) -> dict:
        response = await self.http.get(f"{self.url}{path}", params=params or None)
        if response.status_code != 200:
            raise CodeMissing(f"The mailbox answered HTTP {response.status_code}")
        return response.json()

    async def newest(self, address: str, since: datetime) -> str | None:
        found = await self._get("/api/v1/search", query=f'to:"{address}"', limit="20")
        mine = []
        for item in found.get("messages") or []:
            sent = datetime.fromisoformat(item["Created"])
            receivers = {str(to.get("Address", "")).casefold() for to in item.get("To") or []}
            # The search also finds similar addresses, which belong to other tests.
            if address.casefold() in receivers and sent >= since:
                mine.append((sent, item["ID"]))
        if not mine:
            return None
        message = await self._get(f"/api/v1/message/{max(mine)[1]}")
        return "\n".join((message.get("Subject") or "", message.get("Text") or "",
                          message.get("HTML") or ""))


def plain(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(TAGS.sub(" ", text)))


def find_code(message: str) -> str:
    """The number that follows a word such as code. Any other choice must not be a guess."""
    text = plain(message)
    near = set(NEAR_WORD.findall(text))
    if len(near) == 1:
        return near.pop()
    numbers = set(NUMBER.findall(text))
    if len(numbers) == 1:
        return numbers.pop()
    raise CodeMissing("The message holds no code" if not numbers
                      else "The message holds several numbers, and none is clearly the code")


def find_link(message: str, base_url: str, part: str) -> str:
    """A link of the tested site only. With a part, the link must contain it."""
    links = dict.fromkeys(unescape(link).rstrip(".,;") for link in LINK.findall(message))
    for link in links:
        if part in link and site(link) == site(base_url):
            return link
    raise CodeMissing("The message holds no link to the tested site"
                      + (f" that contains {part}" if part else ""))


def totp(secret: str, moment: float | None = None) -> str:
    """The code an authenticator app shows now (RFC 6238, six digits, 30 seconds)."""
    cleaned = re.sub(r"[\s=-]", "", secret).upper()
    try:
        key = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except binascii.Error as exc:
        raise CodeMissing("The authenticator secret is not valid Base32") from exc
    counter = struct.pack(">Q", int(time.time() if moment is None else moment) // 30)
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    start = digest[-1] & 15
    number = struct.unpack(">I", digest[start:start + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


async def wait_for_message(
    settings: Settings, inbox: InboxInput, authorization: str | None, address: str, began: float,
) -> str:
    """Ask the mailbox until the message is there. Requests pass the same gate as the browser."""
    if inbox.kind == "none":
        raise CodeMissing("Choose a test mailbox in the environment first")
    check_url(inbox.url, settings)
    since = datetime.fromtimestamp(began, UTC) - CLOCK_SKEW
    gate = Gate(inbox.url, settings)
    await gate.start()
    headers = {"Authorization": authorization} if authorization else {}
    deadline = time.monotonic() + inbox.timeout_seconds
    try:
        async with httpx.AsyncClient(proxy=gate.address, timeout=10, trust_env=False,
                                     headers=headers) as http:
            mailbox: Mailbox = Mailpit(inbox.url, http)
            while True:
                try:
                    message = await mailbox.newest(address, since)
                except CodeMissing:
                    raise
                except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
                    raise CodeMissing(
                        f"The mailbox could not be read ({type(exc).__name__})") from exc
                if message:
                    return message
                if time.monotonic() >= deadline:
                    raise CodeMissing(f"No message to {address} arrived within "
                                      f"{inbox.timeout_seconds} seconds")
                await asyncio.sleep(POLL_SECONDS)
    finally:
        await gate.stop()
