"""Before a run: when the site asks for a sign-in, let a person do it in the run's own browser.

The person sees the live pictures and sends clicks and keys. Those are stored encrypted, deleted
when the browser has them, and never written to a log or an event. The result is a saved login.
"""
import asyncio
import re
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, cast
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, StorageState
from pydantic import Field, TypeAdapter
from sqlalchemy import select

from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.budget import Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, StrictModel
from bugpilot_core.database import Project, Run, RunInput, Store, now
from bugpilot_core.page_scripts import SIGN_IN_SIGNS
from bugpilot_core.reliability import browser_crashed
from bugpilot_core.security import PolicyError, site
from bugpilot_core.sessions import (
    delete_storage_state,
    list_storage_states,
    load_storage_state,
    save_storage_state,
    state_cipher,
)

# Titles of the rows in run_inputs that belong to this step.
QUESTION, HAND = "Sign in", "hand"
# A site that shows nothing without a login is worth a longer wait.
WAIT_SECONDS = {"wall": 300, "offer": 90}
POLL_SECONDS = 0.1
WORDS = r"(log[-_ ]?(in|on)|sign[-_ ]?(in|on))"
IN_PATH = re.compile(rf"/({WORDS}|sso|authorize|authenticate)(/|\.\w+$|$)", re.I)
IN_TEXT = re.compile(rf"\b{WORDS}\b", re.I)

Share = Annotated[float, Field(ge=0, le=1)]


class Click(StrictModel):
    type: Literal["click"]
    # Parts of the width and height, because the picture can be shown at any size.
    x: Share
    y: Share


class Scroll(StrictModel):
    type: Literal["scroll"]
    x: Share
    y: Share
    by: float = Field(ge=-5000, le=5000)


class Text(StrictModel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=500)


class Key(StrictModel):
    type: Literal["key"]
    key: Literal["Enter", "Tab", "Shift+Tab", "Backspace", "Delete", "Escape", "Home", "End",
                 "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "ControlOrMeta+a"]


class Finish(StrictModel):
    """done: use what the browser holds now. saved: use the newest saved login. skip: go on."""
    type: Literal["done", "saved", "skip"]
    # Keep the login for later runs of this project.
    keep: bool = False


Hand = Annotated[Click | Scroll | Text | Key | Finish, Field(discriminator="type")]
HANDS = TypeAdapter(list[Hand])


def put(store: Store, settings: Settings, run_id: str, hands: list[Hand]) -> bool:
    """Pass actions on to the run. False when it does not wait for a sign-in."""
    secret = state_cipher(settings).encrypt(HANDS.dump_json(hands)).decode()
    with store.session.begin() as session:
        waiting = session.scalar(select(RunInput).where(
            RunInput.run_id == run_id, RunInput.title == QUESTION, RunInput.status == "waiting",
            RunInput.expires_at > now()))
        if waiting is None:
            return False
        session.add(RunInput(run_id=run_id, title=HAND, status="given", value=secret,
                             expires_at=waiting.expires_at))
    return True


def take(store: Store, settings: Settings, run_id: str) -> list[Hand]:
    with store.session.begin() as session:
        rows = list(session.scalars(select(RunInput).where(
            RunInput.run_id == run_id, RunInput.title == HAND).order_by(RunInput.created_at)))
        secrets = [row.value or "" for row in rows]
        for row in rows:
            session.delete(row)
    return [hand for secret in secrets
            for hand in HANDS.validate_json(state_cipher(settings).decrypt(secret.encode()))]


def forget(store: Store, settings: Settings, run_id: str, project_id: str) -> None:
    """Delete a login that a person gave for this run only. Safe to repeat."""
    with store.session.begin() as session:
        row = session.scalar(select(RunInput).where(
            RunInput.run_id == run_id, RunInput.title == QUESTION, RunInput.value.is_not(None)))
        if row is None or not row.value:
            return
        delete_storage_state(settings, project_id, row.value)
        row.value = None
        run = session.get(Run, run_id)
        if run:
            run.request = {**run.request, "credential_reference": None}


async def asks(page: Page, home: str) -> Literal["wall", "offer"] | None:
    """wall: nothing else can be seen. offer: the page has a way to sign in."""
    try:
        if site(page.url) != site(home):
            return "wall"
    except ValueError:
        return "wall"
    try:
        seen = await page.evaluate(SIGN_IN_SIGNS)
    except PlaywrightError as exc:
        if browser_crashed(exc) or page.is_closed():
            raise
        # It was moving on to another page.
        await page.wait_for_load_state("domcontentloaded", timeout=10_000)
        seen = await page.evaluate(SIGN_IN_SIGNS)
    if IN_PATH.search(urlsplit(page.url).path) or (
            seen["password"] and IN_TEXT.search(f"{seen['title']} {seen['headings']}")):
        return "wall"
    return "offer" if seen["link"] else None


class SignIn:
    def __init__(self, run_id: str, project: Project, settings: Settings, store: Store, emit, control):
        self.run_id, self.project, self.settings = run_id, project, settings
        self.store, self.emit, self.control = store, emit, control
        self.hosts: set[str] = set()
        self.warned = False

    async def run(self, reference: str | None) -> str | None:
        """The login that the run should use."""
        state = load_storage_state(self.settings, self.project.id, reference,
                                   self.project.url) if reference else None
        directory: Path = self.settings.artifact_dir / self.run_id
        longest = max(WAIT_SECONDS.values()) + 120
        meter = Meter(Budget(max_tools=400, max_seconds=min(600, longest)))
        try:
            async with BrowserRuntime(
                self.settings, self.project.url, meter, directory, live=True, anywhere=True,
                storage_state=cast(StorageState | None, state),
            ) as browser:
                assert browser.page
                kind = await asks(browser.page, self.project.url)
                # A site without accounts, or a chosen login that still works.
                if kind is None or (kind == "offer" and reference):
                    return reference
                if browser.certificate and browser.certificate_error != "ERR_CERT_DATE_INVALID" \
                        and not browser.gate.private:
                    # Nobody should type a password into a site that may be a fake.
                    self.emit("sign_in_done", {"result": "unsafe"})
                    return reference
                return await self.wait(browser, kind, reference)
        except PlaywrightError:
            # The run itself opens the site again and reports what is wrong with it.
            self.emit("sign_in_done", {"result": "failed"})
            return reference

    async def wait(self, browser: BrowserRuntime, kind: str, reference: str | None) -> str | None:
        seconds = WAIT_SECONDS[kind]
        saved = list_storage_states(self.settings, self.project.id)
        with self.store.session.begin() as session:
            question = RunInput(run_id=self.run_id, title=QUESTION,
                                expires_at=now() + timedelta(seconds=seconds))
            session.add(question)
            session.flush()
            number, until = question.id, question.expires_at
        self.emit("sign_in_needed", {
            "needed": kind == "wall", "expired": reference is not None,
            "until": until.isoformat(), "saved": bool(saved)})
        result, temporary = "timeout", None
        try:
            while now() < until:
                if await asyncio.to_thread(self.control) == "cancel_requested":
                    result = "cancelled"
                    break
                for hand in await asyncio.to_thread(take, self.store, self.settings, self.run_id):
                    if not isinstance(hand, Finish):
                        await self.act(browser, hand)
                        continue
                    if hand.type == "skip":
                        result = "skipped"
                        return reference
                    if login := await self.finish(browser, hand, saved):
                        result = "signed_in"
                        temporary = login if hand.type == "done" and not hand.keep else None
                        return login
                await self.show(browser)
                await asyncio.sleep(POLL_SECONDS)
        finally:
            with self.store.session.begin() as session:
                row = session.get(RunInput, number)
                if row:
                    row.status = "used" if result == "signed_in" else "expired"
                    row.value = temporary
            await asyncio.to_thread(take, self.store, self.settings, self.run_id)
            self.emit("sign_in_done", {"result": result})
        return reference

    async def show(self, browser: BrowserRuntime) -> None:
        """Show the newest window, because some sites sign in through a small second one."""
        assert browser.context
        pages = [page for page in browser.context.pages if not page.is_closed()]
        if pages and browser.page is not pages[-1]:
            browser.page = pages[-1]
            await browser.show_live(browser.page)
        if browser.page and (host := urlsplit(browser.page.url).hostname):
            self.hosts.add(host)

    async def act(self, browser: BrowserRuntime, hand: Click | Scroll | Text | Key) -> None:
        page = browser.page
        if page is None or page.is_closed():
            return
        size = page.viewport_size or {"width": 1280, "height": 720}
        try:
            if isinstance(hand, Click):
                await page.mouse.click(hand.x * size["width"], hand.y * size["height"])
            elif isinstance(hand, Scroll):
                await page.mouse.move(hand.x * size["width"], hand.y * size["height"])
                await page.mouse.wheel(0, hand.by)
            elif isinstance(hand, Text):
                await page.keyboard.type(hand.text)
            else:
                await page.keyboard.press(hand.key)
        except PlaywrightError as exc:
            if browser_crashed(exc):
                raise

    def problem(self, text: str) -> None:
        self.emit("sign_in_problem", {"text": text})

    async def finish(self, browser: BrowserRuntime, hand: Finish, saved: list) -> str | None:
        """Check the login in a fresh browser profile, as the run will use it."""
        assert browser.context and browser.page
        fresh = None
        if hand.type == "saved":
            if not saved:
                return None
            reference = saved[0][0]
        else:
            if await asks(browser.page, self.project.url) == "wall" and not self.warned:
                self.warned = True
                self.problem("The browser still shows a sign-in page. Finish signing in first, "
                             "or press the button again to go on anyway")
                return None
            state: dict[str, Any] = dict(await browser.context.storage_state())
            try:
                reference = fresh = save_storage_state(
                    self.settings, self.project.id, self.project.url, state, self.hosts)
            except ValueError as exc:
                self.problem("The site has not stored a login yet. Sign in first"
                             if "holds no login" in str(exc)
                             else f"The login could not be stored: {exc}")
                return None
        browser.storage_state = cast(StorageState, load_storage_state(
            self.settings, self.project.id, reference, self.project.url))
        browser.anywhere = False  # The run may not leave the site either.
        try:
            await browser.reset()
            works = await asks(browser.page, self.project.url) != "wall"
        except (PlaywrightError, PolicyError):
            works = False
        finally:
            browser.anywhere = True
        if works:
            return reference
        if fresh:
            delete_storage_state(self.settings, self.project.id, fresh)
        browser.storage_state = None
        self.problem("The saved login no longer works. Sign in again" if hand.type == "saved" else
                     "The site asks for a sign-in again in a new window, so this login cannot be "
                     "used. Try again, or continue without signing in")
        return None
