"""Scoped Playwright runtime: discovery, bounded interaction, and evidence capture."""
import asyncio
import base64
import json
import os
import re
import shutil
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from typing import Any, cast
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit
from uuid import uuid4

from playwright.async_api import (
    Browser,
    BrowserContext,
    FilePayload,
    Locator,
    Page,
    Playwright,
    Request,
    Route,
    StorageState,
    ViewportSize,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

from bugpilot_core.assertions import judge_submission, natively_blocked
from bugpilot_core.budget import BudgetExceeded, Meter
from bugpilot_core.cases import Mock
from bugpilot_core.config import Settings
from bugpilot_core.contracts import (
    ControlRef,
    Dataset,
    FieldInfo,
    FormInfo,
    Outcome,
    RegressionStep,
)
from bugpilot_core.data import (
    A_LATER_DATE,
    ANY_OPTION,
    IDENTIFYING,
    UNCHOSEN,
    classify,
    example_value,
    generate,
    is_chosen,
    repair,
    varied,
)
from bugpilot_core.egress import Certificate, Gate
from bugpilot_core.fixtures import make_file_fixture
from bugpilot_core.lifecycle import (
    HANDS_NAME,
    LIVE_NAME,
    LIVE_PAUSE,
    WATCHED_NAME,
    WATCHED_SECONDS,
)
from bugpilot_core.navigation import (
    RECORD_ID,
    START,
    Move,
    NavigationMemory,
    Place,
    place_from,
    route_of,
)
from bugpilot_core.page_scripts import (
    CALENDAR_DAYS,
    CLOSED_PART,
    COMBOBOX_VALUE,
    CONTENT,
    CONTROL_SELECTOR,
    CONTROLS,
    DISCOVER,
    FREE_FIELDS,
    HANDS,
    IDLE,
    LINK_TO,
    LINKS,
    LOADING,
    OBSERVE,
    OPTIONS,
    PAGE_SUMMARY,
    PLACE,
    PREPARE_SUBMIT,
    STATE,
    SUBMIT_SELECTOR,
    UNMARKED,
)
from bugpilot_core.reliability import (
    UNAVAILABLE,
    ActionLedger,
    ScenarioBlocked,
    StaleFormError,
    browser_crashed,
    state_fingerprint,
)
from bugpilot_core.security import PolicyError, check_url, origin, redact_text, site

__all__ = ["BrowserRuntime", "BudgetExceeded", "Meter", "StaleFormError"]

UNSAFE_PATH = ("logout", "signout", "sign-out", "delete", "remove", "destroy", "unsubscribe", "cancel")
UNSAFE_NAME = re.compile(
    r"\b(log ?out|sign ?out|delete|remove|destroy|unsubscribe|cancel|pay|purchase|buy|order|"
    r"checkout|send|transfer|submit|confirm|reset|clear|deactivate|revoke)\b", re.I,
)
# Looking around cannot change data, because writes are blocked. A control that says it only opens
# something may therefore be called "Purchase", but nothing that leaves or removes is touched.
LEAVES = re.compile(r"\b(log ?out|sign ?out|log ?off|delete|remove|destroy|unsubscribe)\b", re.I)
# Forms that a test of the whole site never sends.
RISKY_SUBMIT = re.compile(
    r"^\W*(log ?out|sign ?out|delete|remove|destroy|unsubscribe|cancel|pay|buy|purchase|checkout|"
    r"place order|send|transfer|approve|reject|deactivate|disable|revoke|refund|publish)\b", re.I)
# Forms that change a record which somebody else made, and pages that only create new ones.
CHANGES_RECORD = re.compile(r"^\W*(update|edit|modify|change|save changes|manage)\b", re.I)
CREATES = re.compile(r"^\W*(create|add|new|register|sign up|record)\b", re.I)
CREATE_PATH = re.compile(r"/(?:new|create|add|register|sign-?up)(?:/|$)", re.I)
SAVE_NAME = re.compile(r"^\W*(save|create|submit|register|sign up|update|add)\b", re.I)
# 17, a long key, or a short prefix with a number: e17, CL-0042. Not v2 or step3.
# How many pages that differ only in their record or query are opened, and the share of the
# budget that looking around may use, so that enough is left for forms and page checks.
MAX_ALIKE = 2
LOOKING_AROUND, OPENING_CONTROLS = 0.4, 0.33
NEXT_NAME = re.compile(r"^\W*(next|continue|proceed)\b", re.I)
BACK_NAME = re.compile(r"^\W*(back|previous|cancel|reset|clear|close)\b", re.I)
EXPLORABLE_ROLES = {"button", "tab", "link", "menuitem", "combobox", "summary"}
MAX_BROWSER_ERRORS = 40
MAX_CONTROLS_PER_PAGE, MAX_CONTROLS_WHOLE = 12, 40
MAX_FREE_FIELDS = 40
MAX_IN_DIALOG = 3
MAX_WIZARD_STEPS = 6
MAX_TABS = 3
MAX_TRACE_BYTES = 25_000_000
MAX_VIDEO_BYTES = 25_000_000
MAX_LOG = 400
VIDEO_WIDTH = 960
OBSERVATION_SECONDS = 3.0
# A saving request that is still under way gets more time before the result counts as unclear.
ANSWER_SECONDS = 15.0
# How often a form is corrected after it said what is wrong, and how many closed parts are opened.
MAX_CORRECTIONS, MAX_PARTS = 4, 4
# Requests that only measure visitors say nothing about a form.
MEASURING = re.compile(r"analytics|telemetry|collect|beacon|sentry|/rum|metrics|segment|hotjar|"
                       r"clarity|posthog|mixpanel|_vercel|/logs?\b", re.I)
SEARCH_BOX = ("input[type=search],[role=searchbox],[role=search] input,"
              "input[placeholder*='search' i],input[aria-label*='search' i]")
EMPTY_LIST = re.compile(
    r"^\W*(no |nothing|not found|loading|type to|start typing|\+|add new|create)", re.I)
# How long a page may take to draw something after its document has loaded.
CONTENT_SECONDS = 15.0
# A page has settled when it asked for nothing for this long. Streams stay open and never end.
QUIET_SECONDS = 0.25
STREAMS = {"eventsource", "websocket", "ping", "media"}
EMPTY_SECONDS = 3.0


class BrowserRuntime:
    def __init__(
        self, settings: Settings, url: str, meter: Meter, directory: Path,
        storage_state: StorageState | None = None, ledger: ActionLedger | None = None,
        live: bool = False, anywhere: bool = False,
    ):
        self.live = live
        self.hands: deque[dict] = deque(maxlen=12)
        self.hand_number = 0
        # Only while a person signs in: many sites do that at another address.
        self.anywhere = anywhere
        self.settings, self.url, self.meter, self.directory = settings, url, meter, directory
        self.storage_state = storage_state
        self.gate = Gate(url, settings)
        self.certificate: Certificate | None = None
        self.certificate_error = ""
        self.ledger = ledger or ActionLedger(meter.budget.max_repeated_state_actions)
        self.pw: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.tabs: list[Page] = []
        self.forms: list[FormInfo] = []
        self.visited_pages: list[str] = []
        self.app_map: dict = self._empty_map()
        self.whole = False
        self.queued: set[str] = set()
        # Where to go on looking around. Empty when that is finished.
        self.looking: dict = {}
        # Every place and every way that was seen, in this run and in earlier ones.
        self.memory = NavigationMemory()
        # The page that is explored now, without anything opened on it.
        self._base_place = START
        # Menus that every page shows are opened once, and their fields are used once.
        self.shared_seen: set[tuple[str, str]] = set()
        # Controls with the same name that led to nothing new on other pages.
        self.barren: Counter[tuple[str, str]] = Counter()
        self.on_page: Callable[[str, int, int], None] = lambda url, done, waiting: None
        self.before_press: Callable[[str, int], None] | None = None
        self.execution_name = ""
        self.press_number = 0
        self.console_errors: list[str] = []
        self.page_errors: list[str] = []
        self.network_failures: list[str] = []
        self.http_errors: list[str] = []
        self.blocked_writes: list[str] = []
        self.blocked_write_count = 0
        self.block_writes = False
        self._opening_page = False
        self.submitted = False
        # Answers to requests that save something, since the last time a form was sent.
        self.writes: list[dict] = []
        self.pending_writes: set[Request] = set()
        # Every request that is under way, and when the last one began or ended.
        self.open_requests: set[Request] = set()
        self.last_traffic = 0.0
        # Breaks or delays requests on purpose. True when it dealt with the request.
        self.fault: Callable[[Route], Awaitable[bool]] | None = None
        # Why a field was left empty although it should have a value.
        self.unfilled: dict[str, str] = {}
        # Fields whose value is a new one in each test, because many forms refuse a duplicate.
        self.varied: set[int] = set()
        self.last_status: int | None = None
        self.relaunches = 0
        self.steps: list[RegressionStep] = []
        self.last_trace: str | None = None
        # Added to requests of the tested site, for tests that sign in with a token.
        self.headers: dict[str, str] = {}
        # Refuse every request that could change something, in every page of this browser.
        self.read_only = False
        self.mocks: list[Mock] = []
        self.mocked: set[str] = set()
        # What the page requested and reported, in order, without contents.
        # Paths that are never opened, not even by a click.
        self.excluded: list[str] = []
        self.log: list[dict] = []
        self.began = time.monotonic()
        self._recording: Path | None = None
        # The name of the recording that is under way, when it is kept in any case.
        self._keep: str | None = None

    @staticmethod
    def _empty_map() -> dict:
        return {"pages": [], "states": [], "navigation": [], "unexplored": [],
                "unreachable_pages": [], "unvisited_pages": [], "blocked_writes": [],
                "fields": [], "similar_pages": 0}

    async def __aenter__(self):
        check_url(self.url, self.settings)
        self.directory.mkdir(parents=True, exist_ok=True)
        await self.gate.start()
        try:
            self.pw = await async_playwright().start()
            try:
                await self.reset()
            except PlaywrightError as exc:
                problem = re.search(r"ERR_CERT_\w+", str(exc))
                if not problem:
                    raise
                await self._accept_certificate(problem[0])
                await self.reset()
            assert self.page
            # Continue on the address the site itself prefers, so no page is counted twice.
            if not self.anywhere and origin(self.page.url) != origin(self.url):
                settled = urlsplit(self.page.url)
                self.url = urlunsplit(
                    urlsplit(self.url)._replace(scheme=settled.scheme, netloc=settled.netloc)
                )
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *_):
        with suppress(PlaywrightError, OSError):
            await self.finish()
        if self.browser:
            with suppress(PlaywrightError):
                await self.browser.close()
        if self.pw:
            await self.pw.stop()
        await self.gate.stop()
        if self.live:
            with suppress(OSError):
                (self.directory / LIVE_NAME).unlink(missing_ok=True)
                (self.directory / HANDS_NAME).unlink(missing_ok=True)
                (self.directory / WATCHED_NAME).unlink(missing_ok=True)

    async def _accept_certificate(self, error: str) -> None:
        """Test the site despite its certificate, and report the certificate as a defect.

        Only the key seen now is accepted, for this run. Chromium reports an expired date only
        when the issuer and the name are right, so a saved login still goes to the right site."""
        if self.storage_state and error != "ERR_CERT_DATE_INVALID" and not self.gate.private:
            raise PolicyError("A saved login is not sent to a site that cannot prove its identity")
        self.certificate, self.certificate_error = await self.gate.certificate(), error
        if self.browser:
            await self.browser.close()
            self.browser = self.context = self.page = None

    async def certificate_problem(self) -> str:
        """Look at the certificate again, so that a replay is a new observation."""
        current = await self.gate.certificate() if self.certificate else None
        if not current:
            return ""
        if self.certificate_error != "ERR_CERT_DATE_INVALID":
            if current != self.certificate:
                return ""
            return ("The certificate belongs to a different address"
                    if self.certificate_error == "ERR_CERT_COMMON_NAME_INVALID"
                    else f"Browsers do not trust the certificate ({self.certificate_error})")
        now = datetime.now(UTC)
        if current.starts > now:
            return f"The certificate is not valid before {current.starts:%B %d, %Y}"
        return f"The certificate expired on {current.ends:%B %d, %Y}" if current.ends < now else ""

    @property
    def launch_args(self) -> list[str]:
        return [f"--ignore-certificate-errors-spki-list={self.certificate.key}"
                ] if self.certificate else []

    async def _launch(self) -> None:
        assert self.pw
        self.browser = await self.pw.chromium.launch(
            proxy={"server": self.gate.address},
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp", *self.launch_args],
        )

    async def route(self, route: Route):
        """Pages may load parts from other sites, but the page itself must stay on this one."""
        request = route.request
        if self._opens_page(request):
            try:
                check_url(request.url, self.settings, None if self.anywhere else self.url)
            except ValueError:
                await route.abort("blockedbyclient")
                return
            if self.is_excluded(request.url):
                await route.abort("blockedbyclient")
                return
        if self.fault and await self.fault(route):
            return
        if (self.block_writes and request.method not in {"GET", "HEAD", "OPTIONS"}
                and not self._only_reads(request)):
            self.blocked_write_count += 1
            if safe_url := self.safe_url(request.url):
                self._append_evidence(self.blocked_writes, f"{request.method} {safe_url}")
            await route.abort("blockedbyclient")
            return
        mock = next((item for item in self.mocks if item.fits(request.method, request.url)), None)
        if mock:
            await self._answer(route, mock)
        elif self.headers and self._same_site(request.url):
            with suppress(PlaywrightError):  # The page may be gone before the answer arrives.
                await self._send_with_login(route)
        else:
            await route.continue_()

    @staticmethod
    def _only_reads(request: Request) -> bool:
        """Searches and GraphQL queries use POST too, although they change nothing."""
        path = urlsplit(request.url).path.casefold().rstrip("/")
        if path.endswith("graphql"):
            try:
                body = json.loads(request.post_data or "")
            except (ValueError, UnicodeDecodeError):
                return False
            queries = [item.get("query", "") if isinstance(item, dict) else ""
                       for item in (body if isinstance(body, list) else [body])]
            return bool(queries) and all(isinstance(text, str) and re.match(
                r"\s*(#.*\s+)*(query\b|\{)", text) and not re.search(r"\bmutation\b", text)
                for text in queries)
        return request.method == "POST" and path.endswith(("/search", "/query", "/filter"))

    def is_excluded(self, url: str) -> bool:
        """The start page always opens. Without it there is nothing to test."""
        path = urlsplit(url).path or "/"
        if not self._same_site(url) or path == (urlsplit(self.url).path or "/"):
            return False
        return any(re.match(".*".join(map(re.escape, item.rstrip("/").split("*"))) + "(/|$)", path)
                   for item in self.excluded)

    async def _send_with_login(self, route: Route) -> None:
        """Add the login header to one request, and never to a redirect that leaves the site.

        The browser repeats added headers on every redirect, also to other sites. So this sends
        each request of the tested site itself and looks at where a redirect leads."""
        request, url = route.request, route.request.url
        method, data = request.method, request.post_data_buffer
        headers = {**request.headers, **{k.lower(): v for k, v in self.headers.items()}}
        for _ in range(10):
            try:
                answer = await route.fetch(url=url, method=method, headers=headers, post_data=data,
                                           max_redirects=0, timeout=30_000)
            except PlaywrightError:
                await route.abort("connectionfailed")
                return
            target = answer.headers.get("location")
            if answer.status not in {301, 302, 303, 307, 308} or not target:
                await route.fulfill(response=answer)
                return
            url = urljoin(url, target)
            if request.is_navigation_request() and (answer.status < 307 or method == "GET"):
                # A new navigation passes through `route` again, which decides about the header.
                where = json.dumps(url).replace("<", "\\u003c")
                await route.fulfill(
                    status=200, content_type="text/html",
                    body=f"<!doctype html><script>location.replace({where})</script>")
                return
            if not self._same_site(url):
                await route.fulfill(response=answer)
                return
            if answer.status < 307 and method not in {"GET", "HEAD"}:
                method, data = "GET", None
        await route.abort("failed")

    async def _answer(self, route: Route, mock: Mock) -> None:
        self.mocked.add(mock.url)
        with suppress(PlaywrightError):  # The page may be gone after the wait.
            await asyncio.sleep(mock.delay_ms / 1000)
            if mock.fail:
                await route.abort("connectionfailed")
            elif isinstance(mock.body, str):
                await route.fulfill(status=mock.status, body=mock.body, content_type="text/plain")
            else:
                await route.fulfill(status=mock.status, json=mock.body)

    def _same_site(self, url: str) -> bool:
        try:
            return site(url) == site(self.url)
        except ValueError:
            return False

    @staticmethod
    def _opens_page(request: Request) -> bool:
        if not request.is_navigation_request():
            return False
        try:
            return request.frame.parent_frame is None
        except PlaywrightError:
            return True  # A new tab has no frame yet.

    async def reset(
        self, url: str | None = None, viewport: tuple[int, int] | None = None, trace: bool = False,
        video: bool = False, keep: str | None = None,
    ) -> None:
        """Open a fresh isolated context, relaunching the browser if it crashed.

        With `keep`, it is recorded into a file of this name, which is complete as soon as the next
        context opens."""
        self.meter.tool("context")
        await self.finish()
        if self.browser is None or not self.browser.is_connected():
            if self.browser is not None:
                self.relaunches += 1
            await self._launch()
        assert self.browser
        size: ViewportSize = (
            {"width": viewport[0], "height": viewport[1]} if viewport
            else {"width": 1280, "height": 720}
        )
        recording: dict[str, Any] = {}
        self._keep = keep
        if video or keep:
            self._recording = self.directory / f"recording-{uuid4().hex}"
            width = min(VIDEO_WIDTH, size["width"])
            recording = {"record_video_dir": self._recording, "record_video_size": {
                "width": width, "height": round(size["height"] * width / size["width"])}}
        if self.headers and self.certificate and not self.gate.private:
            raise PolicyError("A login is not sent to a site that cannot prove its identity")
        self.context = await self.browser.new_context(
            accept_downloads=False, service_workers="block", viewport=size,
            # Chromium already accepted this one certificate. Requests with a login are sent apart.
            ignore_https_errors=bool(self.headers and self.certificate),
            storage_state=cast(StorageState | None, self.storage_state), **recording,
        )
        if trace:
            await self.context.tracing.start(screenshots=True, snapshots=True)
        await self.context.route("**/*", self.route)
        await self.context.route_web_socket("**/*", lambda ws: ws.close())
        self.block_writes = self.read_only
        self.tabs, self.mocks, self.mocked = [], [], set()
        self.log, self.began = [], time.monotonic()
        self.writes, self.pending_writes, self.fault = [], set(), None
        self.clear_evidence()
        self.context.on("page", self._on_tab)
        await self._open_page()
        await self.goto(url or self.url)

    async def finish(self, keep: str | None = None) -> str | None:
        """Close the page. Only then is a recording complete. Returns its name when it is kept."""
        page, folder, keep = self.page, self._recording, keep or self._keep
        self._recording = self._keep = None
        if self.context:
            with suppress(PlaywrightError):
                await self.context.close()
            self.context = None
        if not folder:
            return None
        self.page = None
        try:
            if keep and page and page.video:
                with suppress(PlaywrightError, OSError):
                    recorded = Path(await page.video.path())
                    if 0 < recorded.stat().st_size <= MAX_VIDEO_BYTES:
                        await asyncio.to_thread(recorded.replace, self.directory / keep)
                        return keep
            return None
        finally:
            await asyncio.to_thread(shutil.rmtree, folder, True)

    async def _open_page(self) -> None:
        """Replace the working page. A failed navigation leaves an error page pending that would
        interrupt the next one, so a page is never reused after it failed to navigate."""
        assert self.context
        previous = self.page if self.page and not self.page.is_closed() else None
        self._opening_page = True
        self.open_requests = set()
        try:
            self.page = await self.context.new_page()
        finally:
            self._opening_page = False
        self._watch(self.page)
        if self.live:
            await self.show_live(self.page)
        if previous and previous.context == self.context:
            with suppress(PlaywrightError):
                await previous.close()

    async def show_live(self, page: Page) -> None:
        """Keep the newest picture of this page in a file, for people who watch the run."""
        with suppress(PlaywrightError):
            session = await page.context.new_cdp_session(page)

            async def show(frame: dict) -> None:
                with suppress(PlaywrightError, OSError):
                    if page is self.page:
                        await asyncio.to_thread(
                            self._keep_frame, base64.b64decode(frame["data"]))
                    # Chromium sends the next picture after this answer, so this sets the pace.
                    await asyncio.sleep(LIVE_PAUSE if self.watched() else LIVE_PAUSE * 4)
                    await session.send(
                        "Page.screencastFrameAck", {"sessionId": frame["sessionId"]})

            session.on("Page.screencastFrame", show)
            session.on("Runtime.bindingCalled", lambda call: self._keep_hand(page, call["payload"]))
            world = "bugpilot"
            await session.send("Page.enable")
            await session.send("Runtime.enable")
            await session.send("Runtime.addBinding", {
                "name": "bugpilotHand", "executionContextName": world})
            await session.send("Page.addScriptToEvaluateOnNewDocument", {
                "source": HANDS, "worldName": world, "runImmediately": True})
            await session.send("Page.startScreencast", {
                "format": "jpeg", "quality": 60, "maxWidth": 1280, "maxHeight": 900})

    def _keep_hand(self, page: Page, payload: str) -> None:
        """Remember the last movements for the live view. Never a reason for a run to fail."""
        with suppress(ValueError, KeyError, TypeError, OSError):
            hand = json.loads(payload)
            if page is not self.page or hand["kind"] not in {"move", "click", "type"}:
                return
            same = ("kind", "label")
            if self.hands and hand["kind"] == "type" and all(
                    self.hands[-1][key] == hand[key] for key in same):
                return  # Every letter is reported. The field is enough.
            self.hand_number += 1
            self.hands.append({
                "number": self.hand_number, "kind": hand["kind"],
                "x": min(1.0, max(0.0, float(hand["x"]))), "y": min(1.0, max(0.0, float(hand["y"]))),
                "label": redact_text(str(hand["label"]), 60)})
            part = self.directory / f"{HANDS_NAME}.part"
            part.write_text(json.dumps(list(self.hands)), encoding="utf-8")
            os.replace(part, self.directory / HANDS_NAME)

    def watched(self) -> bool:
        """Is somebody looking at the live view?"""
        with suppress(OSError):
            return time.time() - (self.directory / WATCHED_NAME).stat().st_mtime < WATCHED_SECONDS
        return False

    async def point(self, target: Locator) -> None:
        """Move the pointer first, so that people who watch can follow what is clicked."""
        if self.live:
            with suppress(PlaywrightError):
                if await target.is_visible():
                    await target.hover(timeout=1000)
                    if self.watched():
                        await asyncio.sleep(0.25)

    def _keep_frame(self, data: bytes) -> None:
        part = self.directory / f"{LIVE_NAME}.part"
        part.write_bytes(data)
        os.replace(part, self.directory / LIVE_NAME)

    def _watch(self, page: Page) -> None:
        page.set_default_timeout(5000)
        page.on("console", self._on_console)
        page.on("pageerror", self._on_page_error)
        page.on("requestfailed", self._on_request_failed)
        page.on("response", self._on_response)
        page.on("request", self._on_request)
        page.on("requestfinished", self._on_request_end)
        page.on("dialog", lambda dialog: dialog.dismiss())

    def _on_tab(self, page: Page) -> None:
        if self._opening_page:
            return
        self._watch(page)
        self.tabs.append(page)

    async def collect_tabs(self) -> list[str]:
        """Wait briefly for opened tabs, bound how many stay open, return their full URLs."""
        urls = []
        for index, tab in enumerate(list(self.tabs)):
            with suppress(PlaywrightError):
                await tab.wait_for_load_state("domcontentloaded", timeout=2000)
                urls.append(tab.url)
                if index >= MAX_TABS:
                    await tab.close()
        self.tabs = self.tabs[:MAX_TABS]
        return urls

    def clear_evidence(self) -> None:
        self.console_errors, self.page_errors = [], []
        self.network_failures, self.http_errors = [], []

    def safe_url(self, value: str) -> str | None:
        try:
            check_url(value, self.settings, self.url)
            parsed = urlsplit(value)
            segments = [
                "[REDACTED]" if len(segment) > 40 or re.fullmatch(r"[a-f0-9-]{32,}", segment, re.I)
                else segment
                for segment in parsed.path.split("/")
            ]
            address = origin(value).removesuffix(":443" if parsed.scheme == "https" else ":80")
            return f"{address}{'/'.join(segments)}"
        except (ValueError, PolicyError):
            return None

    def _append_evidence(self, target: list[str], message: str) -> None:
        sanitized = redact_text(message)
        if sanitized and sanitized not in target and len(target) < MAX_BROWSER_ERRORS:
            target.append(sanitized)

    def _note(self, kind: str, **values: Any) -> None:
        if len(self.log) < MAX_LOG:
            self.log.append({"at_ms": round((time.monotonic() - self.began) * 1000), "kind": kind,
                             **values})

    @staticmethod
    def _shown_url(url: str) -> str:
        """The address without its query, where sites put tokens."""
        parsed = urlsplit(url)
        path = "/".join("[REDACTED]" if len(part) > 60 else part for part in parsed.path.split("/"))
        return redact_text(f"{parsed.scheme}://{parsed.netloc.rsplit('@', 1)[-1]}{path}")

    def _on_console(self, message) -> None:
        if message.type in {"error", "warning", "info", "log"}:
            self._note("console", level=message.type, text=redact_text(message.text, 1000))
        if message.type == "error":
            self._append_evidence(self.console_errors, message.text)

    def _on_page_error(self, error) -> None:
        self._note("console", level="exception", text=redact_text(str(error), 1000))
        self._append_evidence(self.page_errors, str(error))
        self._append_evidence(self.console_errors, str(error))

    def _on_request_end(self, request: Request) -> None:
        self.open_requests.discard(request)
        self.last_traffic = time.monotonic()

    def _on_request_failed(self, request) -> None:
        self._on_request_end(request)
        self.pending_writes.discard(request)
        if request.url.startswith("http"):
            self._note("request", method=request.method, url=self._shown_url(request.url),
                       type=request.resource_type, error=request.failure or "request failed")
        safe_url = self.safe_url(request.url)
        if safe_url:
            failure = request.failure or "request failed"
            self._append_evidence(
                self.network_failures,
                f"{request.method} {request.resource_type} {safe_url}: {failure}",
            )

    def _on_request(self, request: Request) -> None:
        if request.resource_type not in STREAMS:
            self.open_requests.add(request)
            self.last_traffic = time.monotonic()
        if (request.method not in {"GET", "HEAD", "OPTIONS"} and not self.block_writes
                and request.resource_type in {"xhr", "fetch", "document"}
                and not MEASURING.search(request.url)):
            self.pending_writes.add(request)

    def _on_response(self, response) -> None:
        request = response.request
        if request in self.pending_writes:
            self.pending_writes.discard(request)
            self.writes.append({"method": request.method, "url": self._shown_url(request.url),
                                "status": response.status})
        if request.url.startswith("http"):
            waited = request.timing.get("responseStart", -1)
            self._note("request", method=request.method, url=self._shown_url(request.url),
                       type=request.resource_type, status=response.status,
                       duration_ms=round(waited) if waited >= 0 else None)
        if response.status >= 400:
            safe_url = self.safe_url(response.url)
            if safe_url:
                self._append_evidence(
                    self.http_errors,
                    f"HTTP {response.status} {response.request.method} {safe_url}",
                )

    async def goto(self, url: str) -> int | None:
        assert self.page
        check_url(url, self.settings, self.url)
        for attempt in range(self.meter.budget.max_retries_per_action + 1):
            self.meter.tool("navigate")
            try:
                response = await self.page.goto(url, wait_until="domcontentloaded", timeout=15000)
                # Many sites draw their page, or move on to a login, after the document has loaded.
                await self.settle()
                await self._wait_for_content()
                if not self.anywhere and site(self.page.url) != site(self.url):
                    await self._open_page()
                    raise PolicyError("This page sends visitors to another site")
                self.last_status = response.status if response else None
                return self.last_status
            except PlaywrightError as exc:
                message = str(exc).lower()
                if browser_crashed(exc):
                    raise
                await self._open_page()
                transient = "timeout" in message or any(m in message for m in UNAVAILABLE)
                if attempt >= self.meter.budget.max_retries_per_action or not transient:
                    raise
                await asyncio.sleep(min(2 ** attempt * 0.25, 2))
        return None

    async def settle(self, timeout: int = 2500) -> bool:
        """Wait until the page has loaded, asks for nothing more and has finished its own work, such
        as making a page from the server usable. False when that takes too long."""
        assert self.page
        deadline = time.monotonic() + timeout / 1000
        with suppress(PlaywrightError):
            await self.page.wait_for_load_state("load", timeout=timeout)
            while (now := time.monotonic()) < deadline:
                quiet = now - self.last_traffic
                if not self.open_requests and quiet >= QUIET_SECONDS:
                    seen = self.last_traffic
                    await self.page.evaluate(IDLE)
                    if seen == self.last_traffic:
                        return True
                    continue
                await asyncio.sleep(0.05 if self.open_requests else QUIET_SECONDS - quiet)
        return False

    async def _wait_for_content(self) -> None:
        """Slow sites first show nothing, or only a loading sign. Testing that would say nothing."""
        assert self.page
        started = time.monotonic()
        limit = min(CONTENT_SECONDS, self.meter.remaining_seconds)
        waited = False
        while (passed := time.monotonic() - started) < limit:
            try:
                content = await self.page.evaluate(CONTENT)
            except PlaywrightError as exc:
                if browser_crashed(exc) or self.page.is_closed():
                    raise
                content = "empty"  # It is moving on to another page.
            if content == "ready":
                break
            quiet = await self.settle(500)
            if quiet and (content == "thin" or passed >= EMPTY_SECONDS):
                break
            waited = True
            await asyncio.sleep(0.1)
        if waited:
            await self.settle(1500)

    async def shows_nothing(self) -> bool:
        assert self.page
        return await self.page.evaluate(CONTENT) == "empty"

    async def state_id(self) -> str:
        assert self.page
        return state_fingerprint(await self.page.evaluate(STATE))

    # Places and the ways between them

    async def look(self) -> Place:
        """Remember what is on the screen now."""
        assert self.page
        place = place_from(await self.page.evaluate(PLACE), self.memory.scope.version)
        place.url = self.safe_url(place.url) or self.url
        place, _ = self.memory.visit(place)
        self.memory.here = place.key
        return place

    def _left_out(self, href: str) -> str:
        """Why a link is never followed."""
        if urlsplit(href).scheme not in {"http", "https"}:
            return "Not a page"
        if site(href) != site(self.url) and not self._same_site(href):
            return "Leads to another site"
        if self.is_excluded(href):
            return "Left out in the settings of this run"
        return "Could sign out, download or change something"

    async def travel(self, page_url: str) -> dict:
        """Go to a page as a person would, over links and menus that worked before.

        Only moves that change nothing are used, and each one has to lead where it led before.
        When that fails, or no way is known, the address is opened directly."""
        assert self.page
        began, taken = time.monotonic(), []
        target = self.memory.place_at(page_url)
        self.block_writes = True
        try:
            if self.page.url.startswith("http"):
                await self.look()
            else:
                self.memory.here = START
            way = self.memory.path(target.key, untried=True) if target else None
            for move in way or []:
                if not await self._take(move):
                    break
                if move.action != "open_address":
                    taken.append(move.name or move.expected)
            here = self.memory.places.get(self.memory.here or "")
            arrived = bool(here and here.route == route_of(page_url) and not here.dialogs)
        except (PlaywrightError, PolicyError) as exc:
            if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                raise
            arrived = False
        finally:
            self.block_writes = self.read_only
        if not arrived:
            taken = []
            await self.goto(page_url)
            place = await self.look()
            self.memory.took(START, "open_address", place.key, expected=self._canonical(page_url))
        return {"to": page_url, "by": "steps" if taken else "address", "steps": taken,
                "duration_ms": round((time.monotonic() - began) * 1000)}

    async def _take(self, move: Move) -> bool:
        """Repeat one known move. True when it led to the expected place."""
        assert self.page
        began, source = time.monotonic(), self.memory.here or START
        reason = ""
        try:
            if move.action == "open_address":
                await self.goto(move.expected)
            elif move.action == "open_link":
                index = await self.page.evaluate(LINK_TO, move.expected)
                if index < 0:
                    raise ScenarioBlocked("The link is no longer on the page")
                self.meter.tool("open_link")
                link = self.page.locator("a[href]").nth(index)
                await self.point(link)
                await link.click(timeout=3000)
                await self.page.wait_for_url(
                    lambda url: route_of(url) == route_of(move.expected), timeout=8000,
                    wait_until="commit")
                await self.settle(1500)
                await self._wait_for_content()
            else:
                await self.open_control(ControlRef(
                    kind="button", role=move.role, name=move.name, nth=move.nth, row=move.row),
                    f"travel {self.meter.tools}")
        except (PlaywrightError, ScenarioBlocked) as exc:
            if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                raise
            reason = str(exc).splitlines()[0][:200]
        place = await self.look()
        if not reason and (place.key != move.target if move.target
                           else place.route != route_of(move.expected)):
            reason = f"It led to {self.memory.label(place.key)}"
        self.memory.took(
            source, move.action, None if reason else place.key, expected=move.expected,
            role=move.role, name=move.name, nth=move.nth, row=move.row, reason=reason,
            duration_ms=round((time.monotonic() - began) * 1000))
        self.memory.here = place.key
        return not reason

    # Discovery

    async def discover(
        self, max_pages: int = 8, explore: bool = True, plain_buttons: bool = False,
        whole: bool = False, resume: dict | None = None,
    ) -> list[FormInfo]:
        """Bounded breadth-first exploration of same-origin pages and disclosure controls.

        Of several waiting pages, one of a kind that was not opened yet comes first. A test of
        the whole site stops after each page with a new form, so that the form is tested while it
        is open, and goes on from `looking`, which is handed back as `resume`."""
        assert self.page
        self.whole = whole
        # Exploration may never starve scenario execution of its tool budget.
        allowance = int(self.meter.budget.max_tools * (OPENING_CONTROLS if whole else 0.25))
        if resume:
            queue, self.queued = list(resume["queue"]), set(resume["queued"])
            remembered = set(resume.get("remembered", []))
            kinds, visited = Counter(resume["kinds"]), set(resume["visited"])
            self.shared_seen = {(a, b) for a, b in resume["shared"]}
            self.barren = Counter({(a, b): count for a, b, count in resume["barren"]})
            allowance, forms = resume["allowance"], list(self.forms)
            spent_steps, spent_seconds = resume["steps"], resume["seconds"]
        else:
            self.shared_seen, self.barren = set(), Counter()
            queue, self.queued = [self.url], {self._canonical(self.url)}
            # Addresses known only from earlier runs.
            remembered: set[str] = set()
            kinds, visited, forms = Counter(), set(), []
            self.visited_pages = []
            self.app_map = self._empty_map()
            spent_steps, spent_seconds = 0, 0.0
        queued = self.queued
        first_step, first_second = self.meter.tools, self.meter.elapsed

        def looked() -> tuple[int, float]:
            return (spent_steps + self.meter.tools - first_step,
                    spent_seconds + self.meter.elapsed - first_second)

        def used(share: float) -> bool:
            steps, seconds = looked()
            return (steps >= self.meter.budget.max_tools * share
                    or seconds >= self.meter.budget.max_seconds * share)

        found_form = False

        def enqueue(source: str, href: str, name: str = "") -> None:
            candidate = self.safe_link(href)
            if candidate is None:
                self.memory.offer(
                    self.memory.here or self._base_place, "open_link", role="link", name=name,
                    expected=self.safe_url(href) or "", status="excluded",
                    reason=self._left_out(href), background=self._base_place)
                return
            if self._canonical(source) != candidate:
                self.memory.offer(self.memory.here or self._base_place, "open_link", role="link",
                                  name=name, expected=candidate, background=self._base_place)
            edge = [self._canonical(source), candidate]
            if edge not in self.app_map["navigation"] and len(self.app_map["navigation"]) < 200:
                self.app_map["navigation"].append(edge)
            if candidate not in queued and len(queued) < max_pages * 20:
                queue.append(candidate)
                queued.add(candidate)

        while queue and len(self.visited_pages) < max_pages and not found_form:
            if whole and used(LOOKING_AROUND):
                break
            # Pages that no earlier run opened come before those that were seen already.
            current = min(queue, key=lambda url: (
                kinds[self.kind_of(url)], whole and self.memory.visited_before(url)))
            queue.remove(current)
            if self._canonical(current) in visited:
                continue
            if whole and kinds[self.kind_of(current)] >= MAX_ALIKE:
                self.app_map["similar_pages"] += 1
                continue
            kinds[self.kind_of(current)] += 1
            self.meter.tool("discover")
            visited.add(self._canonical(current))
            if self._canonical(self.page.url) != self._canonical(current):
                try:
                    await self.goto(current)
                except PolicyError:
                    if not self.visited_pages:
                        raise
                    continue
                except PlaywrightError as exc:
                    if browser_crashed(exc) or not self.visited_pages:
                        raise
                    reason = re.search(r"ERR_[A-Z_]+", str(exc))
                    self.app_map["unreachable_pages"].append({
                        "url": current, "error": reason[0] if reason else type(exc).__name__,
                    })
                    self.memory.took(START, "open_address", None, expected=self._canonical(current),
                                     reason=reason[0] if reason else "It could not be opened")
                    continue
                if current in remembered and (self.last_status or 200) >= 400:
                    # Nothing links to it any more, so this is old knowledge and not a broken link.
                    self.memory.lost(current, f"It now answers {self.last_status}")
                    continue
                # A redirect may land on a page that was already explored.
                final = self._canonical(self.page.url)
                if final != self._canonical(current) and final in visited:
                    continue
                visited.add(final)
            page_url = self.page.url
            place = await self.look()
            self._base_place = place.key
            self.memory.took(START, "open_address", place.key, expected=self._canonical(current))
            self.visited_pages.append(page_url)
            self.on_page(self.safe_url(page_url) or self.url, len(self.visited_pages), len(queue))
            start = len(forms)
            self._add_forms(forms, await self._current_forms(), page_url)
            summary = await self.page.evaluate(PAGE_SUMMARY)
            self.app_map["pages"].append({
                "url": page_url, "status": self.last_status, "state_id": await self.state_id(),
                **summary,
            })
            await self._enqueue_links(page_url, enqueue)
            if whole and len(self.visited_pages) == 1:
                for url in self.memory.unfinished():
                    if (known := self.safe_link(url)) and known not in queued and (
                            len(queued) < max_pages * 20):
                        queue.append(known)
                        queued.add(known)
                        remembered.add(known)
            if whole:
                await self._note_fields(page_url, [])
            if explore and not (whole and used(OPENING_CONTROLS)):
                before = self.meter.tools
                for form in forms[start:]:
                    await self._read_hidden_fields(form, page_url, plain_buttons, allowance)
                allowance -= self.meter.tools - before
                before = self.meter.tools
                await self._explore(page_url, forms, start, enqueue, allowance, plain_buttons)
                allowance -= self.meter.tools - before
            found_form = whole and any(form.visible for form in forms[start:])
        steps, seconds = looked()
        self.looking = {
            "queue": queue, "queued": sorted(queued), "kinds": dict(kinds),
            "visited": sorted(visited), "shared": [list(key) for key in self.shared_seen],
            "barren": [[*key, count] for key, count in self.barren.items()],
            "allowance": allowance, "steps": steps, "seconds": seconds,
            "remembered": sorted(remembered),
        } if found_form and queue else {}
        self.app_map["unvisited_pages"] = [url for url in queue if url not in visited][:50]
        self.app_map["blocked_writes"] = list(self.blocked_writes)
        self.forms = forms
        return forms

    @staticmethod
    def kind_of(url: str) -> str:
        """The address without its query and record numbers: /clients/17 and /clients/18 are alike."""
        parts = urlsplit(url).path.rstrip("/").split("/")
        return "/".join(":id" if RECORD_ID.match(part) else part for part in parts)

    async def free_fields(self) -> list[tuple[FieldInfo, bool]]:
        """Fields outside every form, and whether they belong to a menu that all pages share."""
        assert self.page
        return [(FieldInfo.model_validate(item["field"]), item["shared"])
                for item in await self.page.evaluate(FREE_FIELDS, CONTROL_SELECTOR)]

    async def _note_fields(self, page_url: str, reveal: list[ControlRef]) -> None:
        known = {(item["field"]["label"], item["field"]["kind"])
                 for item in self.app_map["fields"] if item["page_url"] == page_url}
        for field, shared in await self.free_fields():
            key = (field.label, field.kind)
            # Rows of a table repeat the same field. One of them is enough.
            if field.kind in {"file", "password"} or key in known or len(known) >= MAX_FREE_FIELDS:
                continue
            if shared and key in self.shared_seen:
                continue
            if shared:
                self.shared_seen.add(key)
            known.add(key)
            self.app_map["fields"].append({
                "page_url": page_url, "reveal": [ref.model_dump() for ref in reveal],
                "field": field.model_dump()})

    async def use_field(self, field: FieldInfo) -> bool:
        """Put a plausible value into a field that belongs to no form. False when it takes none."""
        assert self.page
        found = next((item for item, _ in await self.free_fields()
                      if (item.label, item.kind) == (field.label, field.kind)), None)
        if found is None:
            raise StaleFormError("The field is no longer on the page")
        body = self.page.locator("html")
        controls = body.locator(CONTROL_SELECTOR)
        target = controls.nth(found.control_indices[0])
        self.meter.tool("fill")
        if found.kind == "combobox":
            await self.point(target)
            await target.click(timeout=3000)
            await asyncio.sleep(0.4)
            current = await target.evaluate(COMBOBOX_VALUE)
            options = [text for text in await target.evaluate(OPTIONS) if text != current]
            if not options:
                await self.page.keyboard.press("Escape")
                return False
            option = self.page.get_by_role("option", name=options[0], exact=True)
            option = option.filter(visible=True).first
            await self.point(option)
            await option.click(timeout=3000)
            return True
        if found.kind in {"select", "radio"} and not found.options:
            return False
        await self._fill(body, controls, found, example_value(found, 42))
        if found.kind in {"search", "text"}:
            await target.press("Enter")
        return True

    def _root(self, index: int) -> Locator:
        """A form by its position, or a marked part of the page that works like one."""
        assert self.page
        return (self.page.locator("form").nth(index) if index < UNMARKED
                else self.page.locator(f'[data-bugpilot-form="{index - UNMARKED}"]'))

    def why_not_sent(self, form: FormInfo) -> str:
        """Why a test of the whole site leaves this form alone."""
        if RISKY_SUBMIT.match(form.submit_label):
            return "this form sends, pays, approves or removes something"
        if not form.fields:
            return "this form has nothing to fill in"
        path = urlsplit(form.page_url or self.url).path
        own_record = any(RECORD_ID.match(part) for part in path.split("/"))
        if (own_record or CHANGES_RECORD.match(form.submit_label)
                or any(ref.row or CHANGES_RECORD.match(ref.name) for ref in form.reveal)):
            return "this form changes a record that exists, which a test would overwrite"
        # A page that creates something may suggest values, such as today or the own company.
        new = CREATE_PATH.search(path) or CREATES.match(form.submit_label) or any(
            CREATES.match(ref.name) for ref in form.reveal)
        if form.prefilled and not new:
            return "this form already holds a record, which a test would overwrite"
        if not (new or form.reveal) and (form.page_form_index or form.index) >= UNMARKED:
            return "nobody can tell whether this form only adds something or would overwrite a record"
        return ""

    def note_untested(self, form: FormInfo, reason: str) -> None:
        self._unexplored(form.page_url or self.url, "form", form.submit_label, reason)

    async def _enqueue_links(self, page_url: str, enqueue) -> None:
        assert self.page
        for link in await self.page.evaluate(LINKS):
            if not link["download"]:
                enqueue(page_url, link["href"], link["name"])

    @staticmethod
    def _add_forms(
        forms: list[FormInfo], found: list[FormInfo], page_url: str,
        reveal: list[ControlRef] | None = None,
    ) -> None:
        for form in found:
            forms.append(form.model_copy(update={
                "index": len(forms), "page_url": page_url, "page_form_index": form.index,
                "reveal": reveal or [],
            }))

    async def _read_hidden_fields(
        self, form: FormInfo, page_url: str, authorized: bool, allowance: int,
    ) -> None:
        """Read dropdown options and, when filling is authorized, fields created by later steps.

        Writes stay blocked and the page is reloaded afterwards, so nothing is left behind."""
        assert self.page
        if not form.visible:
            return
        local = form.page_form_index if form.page_form_index is not None else form.index
        element = self._root(local)
        has_dropdown = any(field.kind == "combobox" for field in form.fields)
        is_wizard = authorized and await self._next_button(element).count() > 0
        # Reserve room for the dropdowns, one fill per field, and the reload.
        if not (has_dropdown or is_wizard) or allowance < len(form.fields) + 4:
            return
        self.block_writes = True
        try:
            await self._read_options(element, form.fields, page_url)
            if is_wizard:
                await self._read_later_steps(element, local, form, page_url)
        except PlaywrightError as exc:
            if browser_crashed(exc):
                raise
        finally:
            await self.leave_page()
            self.block_writes = False
        await self.goto(page_url)

    async def leave_page(self) -> None:
        """Unload the explored document before writes are allowed again."""
        assert self.page
        with suppress(PlaywrightError):
            await self.page.goto("about:blank", timeout=5000)

    def _unexplored(self, page_url: str, role: str, name: str, reason: str) -> None:
        if role not in {"form", "combobox"}:
            later = reason in {"control limit reached", "exploration budget reached"}
            self.memory.offer(
                self._base_place, "open_control", role=role, name=name, reason=reason,
                status="pending" if later else "blocked" if reason == "disabled" else "excluded")
        if name and len(self.app_map["unexplored"]) < (400 if self.whole else 100):
            self.app_map["unexplored"].append(
                {"page_url": page_url, "role": role, "name": name, "reason": reason}
            )

    @staticmethod
    def _next_button(form: Locator) -> Locator:
        return form.get_by_role("button", name=NEXT_NAME).filter(visible=True)

    async def _read_options(self, form: Locator, fields: list[FieldInfo], page_url: str) -> None:
        assert self.page
        controls = form.locator(CONTROL_SELECTOR)
        for field in fields:
            if field.kind != "combobox" or field.options:
                continue
            target = controls.nth(field.control_indices[0])
            self.meter.tool("open_control")
            try:
                await target.click(timeout=2000)
                await asyncio.sleep(0.25)
                field.options = [text for text in await target.evaluate(OPTIONS)
                                 if not (EMPTY_LIST.match(text) or UNCHOSEN.match(text))]
                await self.page.keyboard.press("Escape")
            except PlaywrightError as exc:
                if browser_crashed(exc):
                    raise
            if not field.options and not self.whole:
                self._unexplored(page_url, "combobox", field.label, "options could not be read")

    async def _read_later_steps(
        self, element: Locator, local: int, form: FormInfo, page_url: str,
    ) -> None:
        """Complete each step with valid synthetic values to see the fields it leads to."""
        assert self.page
        controls = element.locator(CONTROL_SELECTOR)
        await self.page.evaluate("window.__bugpilotDocument = true")
        for step in range(1, MAX_WIZARD_STEPS):
            advance = self._next_button(element)
            planned = generate([form], seed=0, max_datasets=1)
            if not planned or not await advance.count():
                return
            try:
                for field in form.fields:
                    if field.wizard_step == step - 1 and await self._ready(controls, field):
                        self.meter.tool("fill")
                        await self._fill(element, controls, field, planned[0].values[str(field.index)])
            except (ScenarioBlocked, StaleFormError) as exc:
                self._unexplored(page_url, "form", form.submit_label, f"step {step}: {exc}")
                return
            self.meter.tool("advance")
            await self.point(advance.first)
            await advance.first.click(timeout=2000)
            await asyncio.sleep(0.3)
            # A real navigation is a new page, not a step of this form.
            if not await self.page.evaluate("window.__bugpilotDocument === true"):
                return
            current = next((f for f in await self._current_forms() if f.index == local), None)
            known = {self._field_signature(field) for field in form.fields}
            created = [field for field in (current.fields if current else [])
                       if field.visible and self._field_signature(field) not in known]
            if not created:
                return
            await self._read_options(element, created, page_url)
            for field in created:
                form.fields.append(field.model_copy(update={
                    "index": len(form.fields), "wizard_step": step,
                }))

    async def _explore(
        self, page_url: str, forms: list[FormInfo], start: int, enqueue, allowance: int,
        plain_buttons: bool,
    ) -> None:
        """Open controls that declare hidden interface. Writes are blocked at the network layer."""
        assert self.page
        controls = await self.page.evaluate(CONTROLS)
        if not controls:
            return
        base = await self.state_id()
        opened, spent_from = 0, self.meter.tools
        try:
            for control in controls:
                reason = self._skip_reason(control, plain_buttons)
                if reason in {"already open", "form field"}:
                    continue
                key = (control["role"], control["name"])
                if self.whole and (control["nth"] or self.barren[key] >= MAX_ALIKE
                                   or (control["shared"] and key in self.shared_seen)):
                    continue  # The same control was opened before, here or on another page.
                if self.whole and control["shared"]:
                    self.shared_seen.add(key)
                limit = MAX_CONTROLS_WHOLE if self.whole else MAX_CONTROLS_PER_PAGE
                if not reason and opened >= limit:
                    reason = "control limit reached"
                # Opening one control costs at most a reload plus the click.
                if not reason and self.meter.tools - spent_from + 2 > allowance:
                    reason = "exploration budget reached"
                if reason:
                    self._unexplored(page_url, control["role"], control["name"], reason)
                    continue
                opened += 1
                if not await self._back_at(page_url, base):
                    self.block_writes = False
                    await self.goto(page_url)
                ref = ControlRef(kind=control["kind"], role=control["role"], row=control["row"],
                                 name=control["name"], nth=control["nth"])
                before = (len(forms), len(self.queued), len(self.app_map["fields"]))
                await self._explore_control(ref, page_url, base, forms, start, enqueue)
                if before == (len(forms), len(self.queued), len(self.app_map["fields"])):
                    self.barren[key] += 1
                for form in forms[start:]:
                    if form.reveal[:1] == [ref]:
                        await self._read_hidden_fields(
                            form, page_url, plain_buttons,
                            allowance - (self.meter.tools - spent_from),
                        )
        finally:
            if opened:
                await self.leave_page()
            self.block_writes = False

    async def _back_at(self, page_url: str, base: str) -> bool:
        """Is the page as it was? Closing what was opened is much faster than loading it again."""
        assert self.page
        for attempt in range(2):
            if self._canonical(self.page.url) != self._canonical(page_url):
                return False
            if await self.state_id() == base:
                return True
            if not self.whole or attempt:
                return False
            await self.page.keyboard.press("Escape")
            await asyncio.sleep(0.3)
        return False

    @staticmethod
    def _skip_reason(control: dict, plain_buttons: bool) -> str:
        if control["disabled"]:
            return "disabled"
        if control["form_field"]:
            return "form field"
        if control["submits"]:
            return "submits a form"
        if control["expanded"] == "true" or control["selected"] == "true":
            return "already open"
        if not control["name"] or len(control["name"]) >= 120:
            return "no usable accessible name"
        unsafe = UNSAFE_NAME if control["kind"] == "button" else LEAVES
        if unsafe.search(control["name"]):
            return "potentially destructive name"
        if control["role"] not in EXPLORABLE_ROLES:
            return "unsupported role"
        if control["kind"] == "button" and not plain_buttons:
            return "effect not declared; needs synthetic-interaction permission"
        if control["kind"] == "button" and control["in_form"]:
            return "button inside a form"
        return ""

    async def _explore_control(
        self, ref: ControlRef, page_url: str, base: str, forms: list[FormInfo], start: int, enqueue,
        inside: ControlRef | None = None,
    ) -> None:
        """Open one control, also one `inside` a dialog that another control opened."""
        assert self.page
        entry: dict = {"page_url": page_url, "control": ref.model_dump(), "effect": "none"}
        self.app_map["states"].append(entry)
        self.block_writes = True
        tabs_before = len(self.tabs)
        source = (self.memory.here or self._base_place) if inside else self._base_place
        began, writes = time.monotonic(), self.blocked_write_count

        def learned(target: str | None, reason: str = "") -> None:
            """What this control does. One that tried to save something is never a way to go."""
            self.memory.took(
                source, "open_control", target, role=ref.role, name=ref.name, nth=ref.nth, row=ref.row,
                reason=reason, duration_ms=round((time.monotonic() - began) * 1000),
                effect="write" if self.blocked_write_count != writes else "read")

        try:
            if self.whole:
                entry["problem"] = await self.trouble_from(
                    lambda: self.open_control(ref, "explore:" + page_url))
            else:
                await self.open_control(ref, "explore:" + page_url)
        except ScenarioBlocked:
            entry["effect"] = "repeated"
            learned(None, "It was tried too often in the same state")
            return
        except PlaywrightError as exc:
            if browser_crashed(exc):
                raise
            entry["effect"] = "not_operable"
            learned(None, "It could not be clicked")
            return
        for href in (await self.collect_tabs())[tabs_before:]:
            entry["effect"] = "opened_tab"
            entry["tab_url"] = self.safe_url(href)
            enqueue(page_url, href)
        for tab in self.tabs[tabs_before:]:
            with suppress(PlaywrightError):
                await tab.close()
        self.tabs = self.tabs[:tabs_before]
        if self._canonical(self.page.url) != self._canonical(page_url):
            entry["effect"] = "navigated"
            entry["target"] = self.safe_url(self.page.url)
            learned((await self.look()).key)
            enqueue(page_url, self.page.url)
            return
        entry["state_id"] = await self.state_id()
        if entry["state_id"] == base:
            return
        learned((await self.look()).key)
        if entry["effect"] == "none":
            entry["effect"] = "revealed"
        await self._enqueue_links(page_url, enqueue)
        if self.whole:
            await self._note_fields(page_url, [inside, ref] if inside else [ref])
        known = {self._form_signature(form): form for form in forms[start:]}
        for found in await (self._settled_forms() if self.whole else self._current_forms()):
            if not found.visible:
                continue
            existing = known.get(self._form_signature(found))
            if existing is None:
                self._add_forms(forms, [found], page_url, [inside, ref] if inside else [ref])
                known[self._form_signature(found)] = forms[-1]
            elif not existing.visible:
                existing.visible, existing.reveal = True, [ref]
                existing.fields = found.fields
        if self.whole and not inside:
            await self._explore_dialog(ref, page_url, base, forms, start, enqueue)

    async def _explore_dialog(
        self, opener: ControlRef, page_url: str, base: str, forms: list[FormInfo], start: int, enqueue,
    ) -> None:
        """A dialog often holds a list of its own, with a button that opens the form for a new entry."""
        assert self.page
        sends = {form.submit_label for form in forms[start:] if form.reveal == [opener]}
        openers = [item for item in await self.page.evaluate(CONTROLS)
                   if item["in_dialog"] and not item["row"] and CREATES.match(item["name"])
                   and item["name"] not in sends and not self._skip_reason(item, True)]
        for number, item in enumerate(openers[:MAX_IN_DIALOG]):
            try:
                if number:
                    self.block_writes = False
                    await self.goto(page_url)
                    self.block_writes = True
                    await self.open_control(opener, "explore:" + page_url)
                await self._explore_control(
                    ControlRef(kind=item["kind"], role=item["role"], name=item["name"], nth=item["nth"]),
                    page_url, base, forms, start, enqueue, opener)
            except (PlaywrightError, ScenarioBlocked) as exc:
                if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                    raise

    async def trouble_from(self, act: Callable[[], Awaitable[Any]]) -> str:
        """Do something and say what broke because of it. Empty when nothing did.

        When a write was blocked, the fault may be BugPilot's own, so that proves nothing."""
        errors, failed = set(self.page_errors), set(self.http_errors)
        writes = self.blocked_write_count
        await act()
        await self.settle(1200)
        if self.blocked_write_count != writes:
            return ""
        broke = [text for text in self.page_errors if text not in errors] + [
            text for text in self.http_errors
            if text not in failed and re.match(r"HTTP 5\d\d ", text)]
        if not broke and await self.shows_nothing():
            broke = ["The page became empty"]
        return redact_text(broke[0], 300) if broke else ""

    def control(self, ref: ControlRef) -> Locator:
        assert self.page
        if ref.role == "summary":
            return self.page.locator("summary").filter(has_text=ref.name, visible=True).nth(ref.nth)
        return self.page.get_by_role(cast(Any, ref.role), name=ref.name, exact=True).nth(ref.nth)

    async def open_control(self, ref: ControlRef, scenario: str) -> None:
        self.ledger.record(scenario, await self.state_id(), "open_control", ref.model_dump())
        self.meter.tool("open_control")
        target = self.control(ref)
        await self.point(target)
        await target.click(timeout=2000)
        await asyncio.sleep(0.2)

    @staticmethod
    def _canonical(url: str) -> str:
        parsed = urlsplit(url)
        return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/",
                           parsed.query, ""))

    def safe_link(self, url: str) -> str | None:
        try:
            check_url(url, self.settings, self.url)
        except (ValueError, PolicyError):
            return None
        if self.is_excluded(url):
            return None
        parsed = urlsplit(url)
        path = parsed.path.lower()
        if any(part in path for part in UNSAFE_PATH):
            return None
        blocked_query_keys = {"token", "access_token", "auth", "code", "key", "session"}
        if any(key.lower() in blocked_query_keys for key, _ in parse_qsl(parsed.query)):
            return None
        return self._canonical(url)

    # Scenario execution

    async def execute(
        self, dataset: Dataset, authorized: bool, evidence_name: str, trace: bool = False,
        record: bool = False,
    ) -> Outcome:
        if not authorized:
            raise PolicyError("Synthetic fill and submission permission is required")
        self.execution_name = evidence_name
        self.press_number = 0
        self.submitted = False
        self.steps = []
        self.last_trace = None
        form_info = next((f for f in self.forms if f.index == dataset.form_index), None)
        if not form_info:
            raise StaleFormError("Form is no longer part of the discovered site")
        page_url = form_info.page_url or self.url
        check_url(page_url, self.settings, self.url)
        # Never trace an authenticated context: traces embed cookies and page content.
        trace = trace and self.storage_state is None
        await self.reset(page_url, trace=trace, keep=f"{evidence_name}.webm" if record else None)
        try:
            return await self._run_scenario(dataset, form_info, page_url, evidence_name)
        finally:
            if trace:
                await self.save_trace(f"{evidence_name}-trace.zip")

    async def save_trace(self, name: str) -> None:
        if not self.context:
            return
        path = self.directory / name
        with suppress(PlaywrightError):
            await self.context.tracing.stop(path=str(path))
            if path.stat().st_size > MAX_TRACE_BYTES:
                path.unlink()
            else:
                self.last_trace = name

    async def _settled_forms(self, seconds: float = 4.0) -> list[FormInfo]:
        """The forms of a page or dialog that has finished loading its fields."""
        assert self.page
        deadline = time.monotonic() + seconds
        before: list | None = None
        while True:
            forms = await self._current_forms()
            now = [self._form_signature(form) for form in forms if form.visible]
            if time.monotonic() >= deadline:
                return forms
            if (not now or now == before) and not await self.page.evaluate(LOADING):
                return forms
            before = now
            await asyncio.sleep(0.25)

    async def _open_form(self, expected: FormInfo, scenario: str) -> FormInfo | None:
        for ref in expected.reveal:
            await self.open_control(ref, scenario)
            self.steps.append(RegressionStep(action="open_control", label=ref.name, control=ref))
        preferred = (expected.page_form_index if expected.page_form_index is not None
                     else expected.index)
        forms = await (self._settled_forms() if self.whole else self._current_forms())
        fresh = self._resolve_form(forms, expected, preferred)
        if fresh:
            # Options and later steps are not in the page yet; carry over what discovery saw.
            for field, known in zip(fresh.fields, expected.fields, strict=False):
                field.options = known.options
            fresh.fields += [field.model_copy() for field in expected.fields if field.wizard_step]
        elif self.whole:
            fresh = self._closest_form(forms, expected)
        return fresh

    @staticmethod
    def _match_fields(fresh: FormInfo, expected: FormInfo) -> dict[int, FieldInfo]:
        """Which field of the form on the page is which field of the form seen before."""
        pairs: dict[int, FieldInfo] = {}
        left = [field for field in expected.fields if not field.wizard_step]
        for exact in (True, False):
            for field in fresh.fields:
                if field.index in pairs:
                    continue
                match = next((item for item in left if item.kind == field.kind and (
                    item.label.casefold() == field.label.casefold() if exact
                    else bool(item.name) and item.name == field.name)), None)
                if match:
                    pairs[field.index] = match
                    left.remove(match)
        return pairs

    def _closest_form(self, forms: list[FormInfo], expected: FormInfo) -> FormInfo | None:
        """Forms of busy applications gain a field or a list entry between two visits."""
        def likeness(form: FormInfo) -> float:
            first = [field for field in expected.fields if not field.wizard_step]
            return len(self._match_fields(form, expected)) / max(len(first), len(form.fields), 1)

        shown = [form for form in forms if form.visible and form.fields
                 and form.submit_label == expected.submit_label]
        best = max(shown, key=likeness, default=None)
        return best if best and likeness(best) >= 0.5 else None

    def _fit(
        self, dataset: Dataset, fresh: FormInfo, expected: FormInfo,
    ) -> tuple[dict[str, str], int | None]:
        """The values of a dataset for the fields that are on the page now."""
        if set(dataset.values) == {str(field.index) for field in fresh.fields}:
            return dict(dataset.values), dataset.invalid_field
        if not self.whole:
            raise StaleFormError("Form changed; dataset no longer matches observed fields")
        pairs = self._match_fields(fresh, expected)
        values, target = {}, None
        for field in fresh.fields:
            known = pairs.get(field.index)
            if known:
                field.options = field.options or known.options
                values[str(field.index)] = dataset.values.get(str(known.index), "")
                if known.index == dataset.invalid_field:
                    target = field.index
            else:
                values[str(field.index)] = example_value(field, dataset.seed + field.index)
        if dataset.invalid_field is not None and target is None:
            raise StaleFormError("Form changed; the tested field is no longer in it")
        return values, target

    async def _run_scenario(
        self, dataset: Dataset, form_info: FormInfo, page_url: str, scenario: str,
    ) -> Outcome:
        assert self.page
        began = time.monotonic()
        try:
            fresh = await self._open_form(form_info, scenario)
        except PlaywrightError as exc:
            if browser_crashed(exc) or not form_info.reveal:
                raise
            fresh = None
        if fresh is None and self.meter.budget.max_retries_per_action:
            # A read-only reload refreshes stale DOM references once; submissions are never
            # repeated automatically as part of recovery.
            self.steps = []
            await self.goto(page_url)
            fresh = await self._open_form(form_info, scenario)
        if fresh is None:
            raise StaleFormError("Form changed; dataset no longer matches observed fields")
        values, target = self._fit(dataset, fresh, form_info)
        self._vary(values, fresh, target, scenario)
        form = self._root(fresh.index)
        if self.whole and (reason := self.why_not_sent(fresh.model_copy(
                update={"page_url": page_url, "reveal": form_info.reveal}))):
            raise ScenarioBlocked(f"Not sent: {reason}")
        controls = form.locator(CONTROL_SELECTOR)
        baseline = await self._snapshot()
        self.unfilled = {}
        pending = list(fresh.fields)
        prevented: list[FieldInfo] = []
        stopped = False
        step = 0
        for _ in range(MAX_WIZARD_STEPS):
            waiting = []
            for field in pending:
                if field.wizard_step > step or not await self._ready(controls, field):
                    waiting.append(field)
                    continue
                self.meter.tool("fill")
                steps = len(self.steps)
                if await self._fill(form, controls, field, values[str(field.index)]):
                    prevented.append(field)
                if field.kind == "combobox" and len(self.steps) > steps:
                    values[str(field.index)] = self.steps[-1].value
            progressed = len(waiting) < len(pending)
            pending = waiting
            if not pending or not progressed:
                break
            advance = self._next_button(form)
            if not await advance.count():
                break
            await self._press(form, advance.first, "advance", scenario)
            await asyncio.sleep(0.25)
            if await self._enter_step(fresh, pending, step + 1):
                step += 1
            if not any([field.wizard_step <= step and await self._ready(controls, field)
                        for field in pending]):
                # The current step refused to advance; observe why instead of forcing a submit.
                stopped = True
                break
        input_prevented = any(field.index == target for field in prevented)
        if any(field.index == target for field in pending) and not stopped:
            raise ScenarioBlocked("The tested field never became reachable in the interface")
        refused = False
        if dataset.fault:
            self.fault = self._break_saving
        if not stopped and not input_prevented:
            refused = not await self._submit(form, scenario, baseline, self._named(fresh))
        snapshot, accepted, rejected = await self._await_verdict(baseline, 0.3 if refused else None)
        rejected = rejected or refused
        corrections: list[dict] = []
        if self.whole and dataset.category == "positive" and dataset.expected == "accept":
            snapshot, accepted, rejected, corrections = await self._correct(
                form, fresh, values, form_info, scenario, (snapshot, accepted, rejected))
        shown = fresh.model_copy(update={
            "fields": [field for field in fresh.fields if field.wizard_step == step],
        })
        outcome = await self._outcome(
            dataset, scenario, snapshot, shown, accepted, rejected or input_prevented,
            submitted=not stopped and not input_prevented and not refused,
            input_prevented=input_prevented, skipped=[field.label for field in pending],
        )
        outcome.corrections = corrections
        outcome.used_values = {field.label: values.get(str(field.index), "")
                               for field in fresh.fields if field.kind != "password"}
        outcome.note = self._explain(outcome, snapshot, fresh.submit_label if refused else "")
        if accepted and self.whole and dataset.category == "positive":
            outcome.persisted = await self._kept(page_url, outcome.used_values, form_info.reveal[:-1])
        outcome.duration_ms = round((time.monotonic() - began) * 1000)
        return outcome

    @staticmethod
    async def _break_saving(route: Route) -> bool:
        if route.request.method in {"GET", "HEAD", "OPTIONS"}:
            return False
        await route.abort("connectionfailed")
        return True

    def _vary(
        self, values: dict[str, str], form: FormInfo, target: int | None, scenario: str,
    ) -> None:
        self.varied = set()
        if not self.whole:
            return
        random = Random(f"{self.directory.name}:{scenario}")
        for field in form.fields:
            key = str(field.index)
            if (field.index != target and field.kind in {"text", "email"}
                    and not field.options and classify(field) in IDENTIFYING and values.get(key)):
                values[key] = varied(values[key], random)
                self.varied.add(field.index)

    @staticmethod
    def _named(form: FormInfo) -> str | None:
        return form.submit_label if form.index >= UNMARKED else None

    def _explain(self, outcome: Outcome, snapshot: dict, disabled: str) -> str:
        """Why a form was refused, or why nobody can tell, in words for the report."""
        if outcome.accepted:
            return ""
        writes = snapshot.get("writes", [])
        if outcome.field_errors:
            note = "; ".join(f"{label}: {text}" for label, text in outcome.field_errors.items())
        elif disabled:
            note = f"The button “{disabled}” stayed disabled"
        elif outcome.rejected:
            note = "; ".join([*outcome.messages, *outcome.alert_messages, *outcome.validation_errors])
        elif writes:
            answers = ", ".join(f"{item['method']} {item['status']}" for item in writes[:3])
            note = f"The server answered {answers}, but the page did not say what happened"
        else:
            note = "The page did not say whether the form was accepted, and nothing was sent"
        if self.unfilled:
            empty = "; ".join(f"{label}: {why}" for label, why in self.unfilled.items())
            note = f"{note}. Left empty: {empty}"
        return redact_text(note.lstrip(". "), 600)

    async def _correct(
        self, form: Locator, fresh: FormInfo, values: dict[str, str], known: FormInfo,
        scenario: str, seen: tuple[dict, bool, bool],
    ) -> tuple[dict, bool, bool, list[dict]]:
        """Read what the form complains about, change those values, and send it again.

        A person who fills in an unknown form does the same. Each round must change something."""
        snapshot, accepted, rejected = seen
        controls = form.locator(CONTROL_SELECTOR)
        corrections: list[dict] = []
        parts = rounds = 0
        while not accepted and rejected and rounds < MAX_CORRECTIONS + MAX_PARTS:
            rounds += 1
            complaints = self._complaints(snapshot)
            current = next((item for item in await self._current_forms()
                            if item.index == fresh.index), None)
            if current is None:
                break
            before = {index: field for field in fresh.fields for index in field.control_indices}
            changed = False
            for field in current.fields:
                message = next((complaints[index] for index in field.control_indices
                                if index in complaints), "")
                old = before.get(field.control_indices[0])
                if old and old.kind == field.kind:
                    field.options, field.index = field.options or old.options, old.index
                else:
                    # It appeared because of another answer.
                    old = None
                    field.index = max([int(key) for key in values] or [0]) + 1
                    message = message or ("required: a new field" if field.required else "")
                if not message or not await self._ready(controls, field):
                    continue
                key = str(field.index)
                left_empty = old is not None and old.label in self.unfilled
                value = repair(field, message, "" if left_empty else values.get(key, ""),
                               len(corrections) + 7)
                if value is None:
                    continue
                if old:
                    self.unfilled.pop(old.label, None)
                steps = len(self.steps)
                try:
                    self.meter.tool("fill")
                    await self._fill(form, controls, field, value)
                except (ScenarioBlocked, StaleFormError, PlaywrightError) as exc:
                    if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                        raise
                    self.unfilled[field.label] = "it could not be filled in"
                    continue
                if field.label in self.unfilled or len(self.steps) == steps:
                    continue
                used = self.steps[-1].value
                known_index = old.index if old and any(
                    item.index == old.index for item in known.fields) else None
                corrections.append({"field": field.label, "message": message,
                                    "from": values.get(key, ""), "to": used, "index": known_index})
                values[key] = used
                if old is None:
                    fresh.fields.append(field)
                changed = True
            if not changed and parts < MAX_PARTS:
                parts += 1
                changed = await self._open_part(form, fresh, values)
            if not changed:
                break
            baseline = await self._snapshot()
            sent = await self._submit(
                form, f"{scenario}:correction-{rounds}", baseline, self._named(fresh))
            snapshot, accepted, rejected = await self._await_verdict(baseline, None if sent else 0.3)
            rejected = rejected or not sent
        return snapshot, accepted, rejected, corrections

    @staticmethod
    def _complaints(snapshot: dict) -> dict[int, str]:
        found = {item["index"]: item["message"] for item in snapshot.get("problems", [])}
        invalid = set((snapshot.get("probe") or {}).get("invalid", []))
        for item in snapshot["validity"]:
            if item["index"] not in found and (item["index"] in invalid or item["flagged"]):
                found[item["index"]] = item["message"] or "required"
        return found

    async def _open_part(self, form: Locator, fresh: FormInfo, values: dict[str, str]) -> bool:
        """Open a closed part of the form that says it is still needed, and fill it in."""
        name = await form.evaluate(CLOSED_PART)
        if not name:
            return False
        self.meter.tool("open_control")
        await form.locator("[data-bugpilot-opened]").last.click(timeout=2000)
        self.steps.append(RegressionStep(action="open_part", label=name))
        await asyncio.sleep(0.4)
        current = next((item for item in await self._settled_forms()
                        if item.index == fresh.index), None)
        controls = form.locator(CONTROL_SELECTOR)
        known = {(field.label, field.kind) for field in fresh.fields}
        filled = False
        for field in current.fields if current else []:
            if (field.label, field.kind) in known or not await self._ready(controls, field):
                continue
            field.index = max([int(key) for key in values] or [0]) + 1
            self.meter.tool("fill")
            steps = len(self.steps)
            try:
                await self._fill(form, controls, field, example_value(field, 42 + field.index))
            except (ScenarioBlocked, StaleFormError, PlaywrightError) as exc:
                if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                    raise
                continue
            if len(self.steps) > steps:
                values[str(field.index)] = self.steps[-1].value
            fresh.fields.append(field)
            filled = True
        return filled

    async def _kept(
        self, page_url: str, used: dict[str, str], around: list[ControlRef],
    ) -> bool | None:
        """Open the page again and look for the new record. A message alone proves nothing."""
        assert self.page
        marks = {label: value for label, value in used.items()
                 if value.startswith("QA") and len(value) >= 6}
        mark = next((value for label, value in marks.items() if re.search(
            r"name|title|reason|subject", label, re.I)), next(iter(marks.values()), ""))
        if not mark:
            return None
        here = urlsplit(page_url)
        if CREATE_PATH.search(here.path):  # The list is one level above the page that creates.
            page_url = urlunsplit(here._replace(path=CREATE_PATH.split(here.path)[0] or "/"))
        try:
            await self.goto(page_url)
            await self.settle(1500)
            for ref in around:  # The list is in the dialog that the form was opened from.
                await self.open_control(ref, f"look again {self.page.url} {self.meter.tools}")
                await self.settle(1500)
            dialogs = self.page.locator("[role=dialog],dialog[open]").filter(visible=True)
            place = dialogs.last if around and await dialogs.count() else self.page.locator("body")
            shown = (await place.inner_text()).casefold()
        except (PlaywrightError, PolicyError) as exc:
            if isinstance(exc, PlaywrightError) and browser_crashed(exc):
                raise
            return None
        if mark.casefold() in shown:
            return True
        # Long lists show only their first page. Their own search knows the rest.
        search = place.locator(SEARCH_BOX).filter(visible=True)
        if not await search.count():
            return None
        await search.first.fill(mark)
        for _ in range(16):
            await asyncio.sleep(0.25)
            found = (await place.inner_text()).casefold()
            if mark.casefold() in found:
                return True
        # A search that changes nothing on the page searches something else.
        return None if found == shown else False

    async def _enter_step(self, form: FormInfo, pending: list[FieldInfo], step: int) -> bool:
        """Locate the fields a wizard step created. False when the step did not appear."""
        wanted = [field for field in pending if field.wizard_step == step]
        if not wanted:
            return False
        current = next((f for f in await self._current_forms() if f.index == form.index), None)
        found = {self._field_signature(field): field for field in (current.fields if current else [])}
        if any(self._field_signature(field) not in found for field in wanted):
            return False
        for field in wanted:
            field.control_indices = found[self._field_signature(field)].control_indices
        return True

    async def _submit(
        self, form: Locator, scenario: str, baseline: dict, named: str | None = None,
    ) -> bool:
        """Press submit, continuing through a final review step that has no fields of its own.

        False when the form keeps its button disabled, which is how some refuse wrong input."""
        previous = None
        for _ in range(MAX_WIZARD_STEPS):
            buttons = form.get_by_role("button")
            # Without a <form>, any button without a type would look like the one that submits.
            submit = (buttons.filter(has_text=named, visible=True) if named
                      else form.locator(SUBMIT_SELECTOR).filter(visible=True))
            if not await submit.count():
                submit = buttons.filter(has_text=SAVE_NAME, visible=True)
            if not await submit.count():
                submit = buttons.filter(has_not_text=BACK_NAME, visible=True)
            if not await submit.count():
                if previous is None:
                    raise ScenarioBlocked("No visible submit control was found")
                return True
            label = (await submit.first.inner_text()).strip()
            if label == previous:
                return True
            if self.whole and not await self._enabled(submit.first):
                return False
            await self._press(form, submit.first, "submit", scenario)
            if not NEXT_NAME.match(label):
                return True
            previous = label
            await asyncio.sleep(0.3)
            if any(judge_submission(await self._snapshot(), baseline)):
                return True
        return True

    @staticmethod
    async def _enabled(button: Locator) -> bool:
        for _ in range(6):
            if await button.is_enabled():
                return True
            await asyncio.sleep(0.25)
        return False

    @staticmethod
    async def _ready(controls: Locator, field: FieldInfo) -> bool:
        """File inputs are commonly hidden behind a styled button but remain operable."""
        if field.kind == "file":
            return True
        index = field.control_indices[0] if field.control_indices else field.index
        return await controls.nth(index).is_visible()

    async def _fill(
        self, form: Locator, controls: Locator, field: FieldInfo, value: str,
    ) -> bool:
        """Fill one control. Return True when the interface refused the exact value."""
        indices = field.control_indices or [field.index]
        target = controls.nth(indices[0])
        step = RegressionStep(
            action="fill", label=field.label, control_index=indices[0], value=value,
            accept=field.accept, multiple=field.multiple, unique=field.index in self.varied,
            by_label=field.kind != "radio" and await self._unique_label(form, target, field.label),
        )
        prevented = False
        await self.point(target)
        if field.kind == "checkbox":
            step.action = "set_checked"
            await target.set_checked(value == "true")
        elif field.kind == "toggle":
            step.action = "toggle"
            if (await target.get_attribute("aria-checked") == "true") != (value == "true"):
                await target.click()
        elif field.kind == "radio":
            step.action = "check"
            if value == "":
                for index in indices:
                    if await controls.nth(index).is_checked():
                        raise ScenarioBlocked("A preselected radio group cannot be left empty")
                return False
            selected = None
            for index in indices:
                if await controls.nth(index).get_attribute("value") == value:
                    selected = index
                    break
            if selected is None:
                raise StaleFormError("Radio option changed after discovery")
            step.control_index = selected
            await controls.nth(selected).check()
        elif field.kind == "select":
            step.action = "select"
            available = await target.evaluate("el => Array.from(el.options).map(o => o.value)")
            if value not in available:
                if value == "":
                    raise ScenarioBlocked("The select has no empty option to choose")
                raise StaleFormError("Select option changed after discovery")
            await target.select_option(value)
        elif field.kind == "combobox":
            step.action = "choose"
            shown = await target.evaluate(COMBOBOX_VALUE)
            if value == "":
                if shown in field.options or is_chosen(field):
                    raise ScenarioBlocked("A preselected dropdown cannot be left empty")
                return False
            if shown == value and is_chosen(field):
                return False  # Choosing it once more would switch it off in some lists.
            chosen = await self._choose(target, value)
            if chosen is None:
                self.unfilled[field.label] = "its list is empty"
                return False
            step.value = chosen
        elif field.kind == "datepicker":
            step.action = "pick_date"
            if value in {"", field.current}:
                if value == "" and is_chosen(field):
                    raise ScenarioBlocked("A date that is already set cannot be left empty")
                return False
            later = value in {A_LATER_DATE, "last"}
            if not await self._pick_date(target, later):
                self.unfilled[field.label] = "its calendar did not open"
                return False
            step.value = "last" if later else "first"
        elif field.kind == "file":
            step.action = "upload"
            if value == "":
                return False
            await target.set_input_files(cast(
                FilePayload | list[FilePayload], make_file_fixture(field.accept, field.multiple)
            ))
        elif field.kind in {"range", "color"}:
            step.action = "set_value"
            await target.evaluate(
                "(element, value) => { element.value = value; "
                "element.dispatchEvent(new Event('input', {bubbles: true})); "
                "element.dispatchEvent(new Event('change', {bubbles: true})); }",
                value,
            )
            prevented = await target.input_value() != value
        else:
            await target.fill(value)
            prevented = await target.input_value() != value
        self.steps.append(step)
        return prevented

    async def _choose(self, target: Locator, value: str) -> str | None:
        """Choose an option by its text, or the first real one. None when there is none."""
        assert self.page
        await target.click()
        if value != ANY_OPTION and await target.evaluate("el => el.tagName === 'INPUT'"):
            await target.fill(value)
        if self.whole or value == ANY_OPTION:
            options: list[str] = []
            for _ in range(12):  # Lists are often loaded when they are opened.
                options = [text for text in await target.evaluate(OPTIONS)
                           if not EMPTY_LIST.match(text) and not UNCHOSEN.match(text)]
                if value in options or (value == ANY_OPTION and options):
                    break
                await asyncio.sleep(0.25)
            if value not in options:
                # The list may have changed since it was read. Any real option will do.
                value = options[0] if options else ""
            if not value:
                await self.page.keyboard.press("Escape")
                return None
        option = self.page.get_by_role("option", name=value, exact=True).filter(visible=True)
        if self.whole and not await option.count():
            # The name for assistive technology may be put together differently from the text.
            option = self.page.get_by_role("option").filter(
                has_text=re.compile(r"\s*".join(map(re.escape, value.split()))), visible=True)
        await self.point(option.first)
        await option.first.click(timeout=3000)
        if self.whole:  # A list for several choices stays open.
            await asyncio.sleep(0.15)
            if await target.get_attribute("aria-expanded") == "true":
                await self.page.keyboard.press("Escape")
        return value

    async def _pick_date(self, target: Locator, later: bool) -> bool:
        assert self.page
        await target.click()
        days = self.page.locator(CALENDAR_DAYS).filter(visible=True)
        for _ in range(8):
            if await days.count():
                break
            await asyncio.sleep(0.2)
        count = await days.count()
        if not count:
            await self.page.keyboard.press("Escape")
            return False
        day = days.nth(count - 1 if later else 0)
        await self.point(day)
        await day.click(timeout=3000)
        await asyncio.sleep(0.15)
        if await target.get_attribute("aria-expanded") == "true":
            await self.page.keyboard.press("Escape")
        return True

    @staticmethod
    async def _unique_label(form: Locator, target: Locator, label: str) -> bool:
        if not label:
            return False
        labelled = form.get_by_label(label, exact=True)
        if await labelled.count() != 1:
            return False
        handle = await target.element_handle()
        return bool(await labelled.evaluate("(el, other) => el === other", handle))

    async def _press(self, form: Locator, button: Locator, action: str, scenario: str) -> None:
        self.ledger.record(scenario, await self.state_id(), action)
        self.meter.tool(action)
        await self.point(button)
        await form.evaluate(PREPARE_SUBMIT, CONTROL_SELECTOR)
        label = re.sub(r"\s+", " ", await button.inner_text()).strip()[:120]
        self.steps.append(RegressionStep(
            action="advance" if action == "advance" else "submit", label=label,
        ))
        # From here on a side effect may exist even if the click itself reports an error.
        self.submitted = True
        if self.before_press:
            self.before_press(self.execution_name, self.press_number)
            self.press_number += 1
        self.writes, self.pending_writes = [], set()
        await button.click()

    async def _snapshot(self) -> dict:
        assert self.page
        snapshot: dict = {}
        for attempt in range(5):
            try:
                snapshot = await self.page.evaluate(OBSERVE)
                break
            except PlaywrightError as exc:
                # A navigation replaced the document while it was being read.
                if browser_crashed(exc) or attempt == 4:
                    raise
                with suppress(PlaywrightError):
                    await self.page.wait_for_load_state("domcontentloaded", timeout=5000)
        for tab in self.tabs[:MAX_TABS]:
            with suppress(PlaywrightError):
                opened = await tab.evaluate(OBSERVE)
                snapshot["statuses"] += opened["statuses"]
                snapshot["alerts"] += opened["alerts"]
        snapshot["writes"] = list(self.writes)
        return snapshot

    async def _await_verdict(
        self, baseline: dict, seconds: float | None = None,
    ) -> tuple[dict, bool, bool]:
        """Poll for a bounded UI response. Never infer success from lack of an exception."""
        began = time.monotonic()
        deadline = began + (seconds or OBSERVATION_SECONDS)
        while True:
            snapshot = await self._snapshot()
            accepted, rejected = judge_submission(snapshot, baseline)
            if accepted or rejected:
                if natively_blocked(snapshot):
                    return snapshot, accepted, rejected
                # Re-read once so an optimistic message replaced by an error is not trusted.
                await asyncio.sleep(0.15)
                snapshot = await self._snapshot()
                return snapshot, *judge_submission(snapshot, baseline)
            if self.pending_writes and seconds is None:
                deadline = min(began + ANSWER_SECONDS, time.monotonic() + 1.5)
            if time.monotonic() >= deadline:
                return snapshot, False, False
            await asyncio.sleep(0.1)

    async def _outcome(
        self, dataset: Dataset, evidence_name: str, snapshot: dict, form: FormInfo,
        accepted: bool, rejected: bool, *, submitted: bool, input_prevented: bool,
        skipped: list[str],
    ) -> Outcome:
        self.meter.tool("observe")
        invalid = {item["index"] for item in snapshot["validity"]
                   if not item["valid"] or item["flagged"]}
        screenshot = await self.screenshot(f"{evidence_name}.png")
        complaints = {item["index"]: item["message"] for item in snapshot.get("problems", [])}
        invalid |= set(complaints)
        about = {field.label: redact_text(complaints[index], 200) for field in form.fields
                 for index in field.control_indices or [field.index] if index in complaints}
        if snapshot.get("general"):
            about["The form"] = redact_text("; ".join(snapshot["general"]), 300)
        return Outcome(
            messages=[redact_text(item["text"], 300) for item in snapshot.get("toasts", [])],
            field_errors=about,
            writes=[f"{item['method']} {item['status']} {item['url']}"
                    for item in snapshot.get("writes", [])][:10],
            dataset_id=dataset.id,
            accepted=accepted and not rejected,
            rejected=rejected,
            text=snapshot["text"],
            screenshot=screenshot,
            url=snapshot["url"],
            page_title=snapshot["title"],
            status_messages=snapshot["statuses"],
            alert_messages=snapshot["alerts"],
            validation_errors=list(dict.fromkeys(
                item["message"].strip() for item in snapshot["validity"] if item["message"].strip()
            )),
            invalid_fields=[field.label for field in form.fields if any(
                index in invalid for index in (field.control_indices or [field.index])
            )],
            console_errors=list(self.console_errors),
            page_errors=list(self.page_errors),
            network_failures=list(self.network_failures),
            http_errors=list(self.http_errors),
            state_id=await self.state_id(),
            submitted=submitted,
            input_prevented=input_prevented,
            skipped_fields=skipped,
            opened_tabs=[safe for url in await self.collect_tabs()
                         if (safe := self.safe_url(url))],
        )

    async def screenshot(self, name: str, full_page: bool = True) -> str:
        assert self.page
        await self.page.screenshot(
            path=str(self.directory / name), full_page=full_page,
            mask=[self.page.locator('input[type="password"]')], mask_color="#b9bdb8",
        )
        return name

    async def _current_forms(self) -> list[FormInfo]:
        assert self.page
        return [FormInfo.model_validate(item)
                for item in await self.page.evaluate(DISCOVER, CONTROL_SELECTOR)]

    @staticmethod
    def _field_signature(field: FieldInfo) -> tuple:
        # Dropdown options are unknown until it is opened, so they do not identify the field.
        hint = field.kind in {"combobox", "datepicker"} and field.label == field.current
        return ("" if hint else field.label.strip().casefold(), field.kind, field.name, field.placeholder,
                field.autocomplete, field.required, field.min_length, field.max_length,
                field.min_value, field.max_value, field.step, field.accept, field.multiple,
                () if field.kind == "combobox" else tuple(field.options))

    @classmethod
    def _form_signature(cls, form: FormInfo) -> tuple:
        """Identify a form by the fields it has when it is first shown."""
        return tuple(cls._field_signature(field) for field in form.fields if not field.wizard_step)

    @classmethod
    def _resolve_form(
        cls, forms: list[FormInfo], expected: FormInfo, preferred_index: int
    ) -> FormInfo | None:
        preferred = next((form for form in forms if form.index == preferred_index), None)
        signature = cls._form_signature(expected)
        if preferred and cls._form_signature(preferred) == signature:
            return preferred
        matches = [form for form in forms if cls._form_signature(form) == signature]
        return matches[0] if len(matches) == 1 else None
