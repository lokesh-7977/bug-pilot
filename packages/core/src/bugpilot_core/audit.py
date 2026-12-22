"""Deterministic page audits: runtime errors, links, axe-core, responsive layout, controls.

No model is involved. Each observation comes from a fresh browser context, and a candidate only
becomes a verified finding after the same measurement is repeated in another fresh context.
"""
import asyncio
import re
from collections import Counter, deque
from contextlib import suppress
from functools import lru_cache
from importlib.resources import files
from typing import cast
from urllib.parse import urljoin, urlsplit

import httpx
from playwright.async_api import Error as PlaywrightError

from bugpilot_core.browser import UNSAFE_NAME, UNSAFE_PATH, BrowserRuntime
from bugpilot_core.budget import BudgetExceeded
from bugpilot_core.contracts import (
    AuditCheck,
    AuditObservation,
    ControlRef,
    FieldInfo,
    Finding,
    RunRequest,
)
from bugpilot_core.findings import Severity, classify_reproduction
from bugpilot_core.page_scripts import (
    AXE_RUN,
    CONTROLS,
    LINKS,
    LOADING,
    OVERFLOW,
    PERFORMANCE,
)
from bugpilot_core.reliability import (
    ScenarioBlocked,
    StaleFormError,
    browser_crashed,
    digest,
    normalize_text,
)
from bugpilot_core.security import PolicyError, check_url, origin, redact_text, site

VIEWPORTS: dict[str, tuple[int, int]] = {
    "desktop": (1440, 900), "tablet": (768, 1024), "mobile": (390, 844),
}
VIEWPORT_CHECKS: dict[str, set[AuditCheck]] = {
    "desktop": {"runtime", "links", "accessibility", "responsive", "controls", "performance",
                "inputs"},
    "tablet": {"responsive"},
    "mobile": {"responsive", "controls"},
}
# Conformance rules only. axe "best-practice" rules are advice, not a defect expectation.
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
AXE_SEVERITY: dict[str, Severity] = {
    "critical": "high", "serious": "medium", "moderate": "low", "minor": "informational",
}
# Defects that a person can see happen. The others are measured, so a recording would show nothing.
VISIBLE: set[AuditCheck] = {"runtime", "links", "controls", "responsive", "inputs"}
MAX_LINKS = 25
MAX_CONTROLS = 5
# Responses that describe access or method policy rather than a broken link.
EXPECTED_LINK_STATUS = {401, 403, 405, 429}
REPLAY_TOOLS = 8
MIN_SECONDS = 15
# "Poor" in the Core Web Vitals. The other two limits are BugPilot's own.
MAX_PAINT_MS, MAX_SHIFT, MAX_FIRST_BYTE_MS = 4000, 0.25, 1800
MAX_REQUEST_MS, MAX_PAGE_BYTES = 3000, 5_000_000

# rule: (severity, grounded, title, expected behaviour, source of the expectation)
RULES: dict[str, tuple[Severity, bool, str, str, str]] = {
    "page-http-error": ("high", True, "Page responds with an HTTP error",
                        "A page linked by the application loads successfully",
                        "HTTP status of the main document"),
    "empty-page": ("high", True, "The page stays empty",
                   "The page shows something to its visitors",
                   "No visible text, picture or control after a bounded wait"),
    "bad-certificate": ("high", True, "Browsers warn visitors that this site is not safe",
                        "The site has a valid security certificate",
                        "Certificate check made by Chromium"),
    "unhandled-exception": ("medium", True, "Unhandled JavaScript exception on page load",
                            "The page loads without an unhandled JavaScript exception",
                            "Browser pageerror event"),
    "server-error": ("medium", True, "Page load triggers a server error",
                     "Requests made by the page are handled without a server error",
                     "Observed same-origin HTTP response"),
    "missing-resource": ("low", True, "Page requests a resource that does not exist",
                         "Resources requested by the page exist",
                         "Observed same-origin HTTP response"),
    "failed-request": ("low", True, "Same-origin request fails on page load",
                       "Same-origin requests made by the page complete",
                       "Browser requestfailed event"),
    "persistent-loading": ("medium", False, "Loading state does not resolve",
                           "Loading indicators resolve after the page becomes idle",
                           "Loading indicator still visible after a bounded wait"),
    "broken-link": ("medium", True, "Link leads to an HTTP error",
                    "Same-origin links resolve to an available page",
                    "HTTP status of the link target"),
    "horizontal-overflow": ("medium", True, "Page content overflows the viewport",
                            "Content fits the viewport width without horizontal scrolling",
                            "Measured document width against viewport width"),
    "slow-page": ("medium", True, "The main content appears late",
                  "The largest element is shown within 4 seconds",
                  "Largest Contentful Paint. Core Web Vitals call more than 4 seconds poor"),
    "layout-shift": ("low", True, "The page moves while it loads",
                     "Content stays where it is while the page loads",
                     "Cumulative Layout Shift. Core Web Vitals call more than 0.25 poor"),
    "slow-server": ("medium", True, "The server takes long to answer",
                    "The first byte of the page arrives within 1.8 seconds",
                    "Time to First Byte. web.dev calls more than 1.8 seconds poor"),
    "slow-request": ("low", True, "A request takes long",
                     "Requests of the page finish within 3 seconds",
                     "Duration measured by the browser. The limit is BugPilot's own"),
    "heavy-page": ("low", True, "The page loads a lot of data",
                   "The page loads with less than 5 MB",
                   "Transferred bytes measured by the browser. The limit is BugPilot's own"),
    "unresponsive-control": ("medium", True, "Disclosure control does not respond",
                             "Activating a control with aria-expanded changes the interface",
                             "ARIA disclosure contract (aria-expanded)"),
    "field-breaks-page": ("medium", True, "Using a field causes an error",
                          "A field accepts a plausible value without an error",
                          "JavaScript exception, server error or empty page after using the field"),
    "action-breaks-page": ("medium", True, "Using a control causes an error",
                           "A control works without an error",
                           "JavaScript exception, server error or empty page after the click"),
}

# What a person does, after opening the page, to see the same problem.
STEPS = {
    "runtime": "Look at the console and network panels for {target}",
    "links": "Follow the link to {target}",
    "accessibility": "Run the axe-core rule {rule} and look at {target}",
    "responsive": "Scroll sideways and look at {target}",
    "controls": "Use {target}",
    "inputs": "Use {target}",
    "performance": "Record the load in the performance panel and look at {target}",
    "bad-certificate": "Read the security warning that the browser shows for {target}",
}


@lru_cache(maxsize=1)
def _axe_source() -> str:
    return files("bugpilot_core").joinpath("vendor/axe.min.js").read_text(encoding="utf-8")


def observation_key(item: AuditObservation) -> str:
    scope = item.viewport if item.check == "responsive" else ""
    return digest([item.check, item.rule, normalize_text(item.target), scope])


class Auditor:
    def __init__(self, browser: BrowserRuntime, request: RunRequest, emit, cancelled=lambda: False):
        self.browser, self.request, self.emit = browser, request, emit
        self.cancelled = cancelled
        self.checks: set[AuditCheck] = set(request.audits) | ({"inputs"} if request.whole_site else set())
        # What looking around found: fields outside forms, and controls that caused an error.
        self.found = browser.app_map
        # Page and label of each field that was really used.
        self.used: set[tuple[str, str]] = set()
        self.link_status: dict[str, int] = {}
        self.axe_version: str | None = None
        # Speed of each page, also when nothing is wrong with it.
        self.speed: dict[str, dict] = {}
        # Recordings of repeat checks that showed the defect again.
        self.videos: dict[str, str] = {}

    def beside(self, browser: BrowserRuntime) -> "Auditor":
        """Another browser that works on the same audit."""
        other = Auditor(browser, self.request, self.emit, self.cancelled)
        other.link_status, other.speed = self.link_status, self.speed
        other.found, other.used = self.found, self.used
        return other

    def _observation(
        self, check: AuditCheck, rule: str, target: str, viewport: str, detail: str, **extra,
    ) -> AuditObservation:
        assert self.browser.page
        page_url = self.browser.safe_url(self.browser.page.url) or self.browser.url
        return AuditObservation(
            check=check, rule=rule, target=target[:400], page_url=page_url, viewport=viewport,
            detail=redact_text(detail, 600), **extra,
        )

    async def observe(
        self, url: str, viewport: str, checks: set[AuditCheck], name: str, record: str | None = None,
    ) -> list[AuditObservation]:
        """Measure one page at one viewport in a fresh isolated context."""
        browser = self.browser
        await browser.reset(url, viewport=VIEWPORTS[viewport], keep=record)
        status = browser.last_status
        await browser.settle()
        assert browser.page
        shot = await browser.screenshot(f"{name}.png")
        found: list[AuditObservation] = []
        if "performance" in checks:
            # First: the other checks work on the page, which would count as slowness.
            found += await self._performance(viewport)
        if "runtime" in checks:
            found += await self._runtime(viewport, status)
        if "responsive" in checks:
            found += await self._responsive(viewport)
        if "accessibility" in checks:
            found += await self._accessibility(viewport)
        if "links" in checks:
            found += await self._links(viewport)
        if "controls" in checks:
            # Last: opening controls changes the page being measured.
            found += await self._controls(viewport, name)
        if "inputs" in checks:
            found += await self._inputs(url, viewport, name)
        for item in found:
            item.screenshot = shot
        return found

    async def _runtime(self, viewport: str, status: int | None) -> list[AuditObservation]:
        browser = self.browser
        assert browser.page
        found = []
        path = browser.safe_url(browser.page.url) or browser.url
        if problem := await browser.certificate_problem():
            found.append(self._observation(
                "runtime", "bad-certificate", urlsplit(browser.url).netloc, viewport, problem,
            ))
        # A linked page may ask for a login. On the first page it means nothing could be tested.
        policy = status in EXPECTED_LINK_STATUS and path.rstrip("/") != browser.url.rstrip("/")
        if status and status >= 400 and not policy:
            found.append(self._observation(
                "runtime", "page-http-error", path, viewport, f"HTTP {status} for {path}",
            ))
        elif await browser.shows_nothing():
            found.append(self._observation(
                "runtime", "empty-page", path, viewport,
                "Nothing was visible, although BugPilot waited for the page to draw itself",
            ))
        for message in browser.page_errors:
            found.append(self._observation(
                "runtime", "unhandled-exception", normalize_text(message), viewport, message,
            ))
        for message in browser.http_errors:
            match = re.match(r"HTTP (\d{3}) (\w+) (\S+)", message)
            if not match or match[3] == path or match[3].endswith("/favicon.ico"):
                continue
            code = int(match[1])
            if code < 500 and code not in {404, 410}:
                continue
            found.append(self._observation(
                "runtime", "server-error" if code >= 500 else "missing-resource",
                f"{match[2]} {match[3]}", viewport, message,
            ))
        for message in browser.network_failures:
            # Aborted requests are normal during navigation; blocked ones are this runtime's policy.
            if "ERR_ABORTED" in message or "ERR_BLOCKED_BY_CLIENT" in message:
                continue
            found.append(self._observation(
                "runtime", "failed-request", message.split(": ")[0], viewport, message,
            ))
        if await browser.page.evaluate(LOADING):
            await asyncio.sleep(4)
            for text in (await browser.page.evaluate(LOADING))[:1]:
                found.append(self._observation(
                    "runtime", "persistent-loading", text, viewport,
                    f"Still visible several seconds after load: {text}",
                ))
        return found

    async def _performance(self, viewport: str) -> list[AuditObservation]:
        browser = self.browser
        assert browser.page
        measured = await browser.page.evaluate(PERFORMANCE)
        path = browser.safe_url(browser.page.url) or browser.url
        slow = [{**item, "url": safe} for item in measured["slowest"]
                if (safe := browser.safe_url(item["url"]))]
        self.speed.setdefault(path, {**measured, "page_url": path, "slowest": slow[:5]})
        found = []

        def add(rule: str, target: str, detail: str) -> None:
            found.append(self._observation("performance", rule, target, viewport, detail))

        if (paint := measured["largest_paint_ms"] or 0) > MAX_PAINT_MS:
            add("slow-page", path, f"The largest element ({measured['largest_element'] or 'unknown'}) "
                                   f"appeared after {paint / 1000:.1f} seconds")
        if measured["layout_shift"] > MAX_SHIFT:
            add("layout-shift", path, f"Layout shift {measured['layout_shift']:.2f}. "
                                      f"Moved most: {measured['moved_element'] or 'unknown'}")
        if measured["first_byte_ms"] > MAX_FIRST_BYTE_MS:
            add("slow-server", path, "The first byte arrived after "
                                     f"{measured['first_byte_ms'] / 1000:.1f} seconds")
        if measured["bytes"] > MAX_PAGE_BYTES:
            add("heavy-page", path, f"The page loaded {measured['bytes'] / 1_000_000:.1f} MB "
                                    f"in {measured['requests']} requests")
        for item in slow:
            if item["ms"] > MAX_REQUEST_MS:
                add("slow-request", item["url"], f"It took {item['ms'] / 1000:.1f} seconds")
        return found

    async def _responsive(self, viewport: str) -> list[AuditObservation]:
        assert self.browser.page
        measured = await self.browser.page.evaluate(OVERFLOW)
        if not measured["excess"]:
            return []
        offenders = measured["offenders"]
        path = urlsplit(self.browser.page.url).path or "/"
        return [self._observation(
            "responsive", "horizontal-overflow", offenders[0] if offenders else path, viewport,
            f"Document is {measured['excess']}px wider than the {measured['width']}px viewport; "
            f"widest elements: {', '.join(offenders) or 'not identified'}",
        )]

    async def _accessibility(self, viewport: str) -> list[AuditObservation]:
        assert self.browser.page
        self.browser.meter.tool("accessibility_audit")
        await self.browser.page.evaluate(_axe_source())
        result = await self.browser.page.evaluate(AXE_RUN, AXE_TAGS)
        self.axe_version = result["version"]
        return [self._observation(
            "accessibility", rule["id"], " | ".join(node["target"] for node in rule["nodes"]),
            viewport, f"{rule['help']}. {rule['nodes'][0]['summary'] if rule['nodes'] else ''}",
            impact=rule["impact"], help_url=rule["help_url"], occurrences=rule["count"],
        ) for rule in result["violations"]]

    async def _fetch_status(self, url: str) -> int | None:
        """Read a same-origin link without following redirects outside the authorized origin."""
        assert self.browser.context
        for _ in range(4):
            response = await self.browser.context.request.get(
                url, max_redirects=0, timeout=5000, fail_on_status_code=False,
                ignore_https_errors=self.browser.certificate is not None,
            )
            status = response.status
            location = response.headers.get("location")
            await response.dispose()
            if status not in {301, 302, 303, 307, 308} or not location:
                return status
            url = urljoin(url, location)
            try:
                check_url(url, self.browser.settings, self.browser.url)
            except PolicyError:
                return None
        return None

    def external_link(self, href: str) -> str | None:
        allowed = self.browser.settings.external_link_origins
        if not allowed:
            return None
        try:
            parts = urlsplit(href)
            if parts.scheme != "https" or parts.query or site(href) == site(self.browser.url):
                return None
            if origin(href) not in {origin(s.strip()) for s in allowed.split(",") if s.strip()}:
                return None
            check_url(href, self.browser.settings)
            if self.browser.is_excluded(href) or any(p in parts.path.lower() for p in UNSAFE_PATH):
                return None
            return parts._replace(fragment="").geturl()
        except ValueError:
            return None

    async def _links(self, viewport: str) -> list[AuditObservation]:
        assert self.browser.page
        targets = dict.fromkeys(
            safe for link in await self.browser.page.evaluate(LINKS)
            if not link["download"] and (safe := self.browser.safe_link(link["href"])
                                         or self.external_link(link["href"]))
        )
        found = []
        for target in targets:
            if target not in self.link_status:
                if len(self.link_status) >= MAX_LINKS:
                    break
                self.browser.meter.tool("link_check")
                try:
                    if self.external_link(target):
                        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
                            self.link_status[target] = (await client.head(target)).status_code
                    else:
                        self.link_status[target] = await self._fetch_status(target) or 0
                except (PlaywrightError, httpx.HTTPError):
                    self.link_status[target] = 0
            status = self.link_status[target]
            if status >= 400 and status not in EXPECTED_LINK_STATUS:
                safe = self.browser.safe_url(target) or target
                found.append(self._observation(
                    "links", "broken-link", safe, viewport, f"HTTP {status} for {safe}",
                ))
        return found

    async def _controls(self, viewport: str, name: str) -> list[AuditObservation]:
        """Check only controls that promise, through aria-expanded, to change the interface."""
        browser = self.browser
        assert browser.page
        page_url = browser.page.url
        promised = [
            item for item in await browser.page.evaluate(CONTROLS)
            if item["expanded"] == "false" and not item["disabled"] and not item["submits"]
            and item["name"] and len(item["name"]) < 120 and not UNSAFE_NAME.search(item["name"])
            and item["role"] in {"button", "link", "tab", "menuitem", "combobox", "summary"}
        ][:MAX_CONTROLS]
        found = []
        changed = False
        for item in promised:
            if changed:
                browser.block_writes = False
                await browser.goto(page_url)
                await browser.settle(1000)
            ref = ControlRef(kind=item["kind"], role=item["role"], name=item["name"], nth=item["nth"])
            before, writes = await browser.state_id(), browser.blocked_write_count
            browser.block_writes = True
            try:
                await browser.open_control(ref, f"{name}:{ref.role}:{ref.name}:{ref.nth}")
                changed = browser.page.url != page_url or await browser.state_id() != before
                detail = "Clicking produced no change in expanded state or visible interface"
            except ScenarioBlocked:
                continue
            except PlaywrightError as exc:
                if "has been closed" in str(exc).lower():
                    raise
                changed = False
                detail = "The control could not be activated; it may be covered or detached"
            # A blocked write may be exactly what would have updated the interface: no conclusion.
            if not changed and browser.blocked_write_count == writes:
                found.append(self._observation(
                    "controls", "unresponsive-control", f"{ref.role} {ref.name}", viewport, detail,
                ))
        browser.block_writes = False
        return found

    async def _inputs(self, url: str, viewport: str, name: str) -> list[AuditObservation]:
        """Use every field that belongs to no form, and repeat each click that caused an error.

        Requests that would change something are blocked meanwhile, so filters work and saves do not."""
        browser = self.browser
        fields = [item for item in self.found.get("fields", []) if item["page_url"] == url]
        broken = [item for item in self.found.get("states", [])
                  if item["page_url"] == url and item.get("problem")]
        groups: dict[str, list[dict]] = {}
        for item in fields:
            groups.setdefault(str(item["reveal"]), []).append(item)
        found = []

        async def start(reveal: list[dict]) -> None:
            browser.block_writes = False
            await browser.goto(url)
            browser.block_writes = True
            for ref in reveal:
                await browser.open_control(ControlRef.model_validate(ref), f"{name}:{ref['name']}")

        try:
            for items in groups.values():
                fresh = False
                for item in items:
                    field = FieldInfo.model_validate(item["field"])
                    used = False

                    async def use(field: FieldInfo = field) -> None:
                        nonlocal used
                        used = await browser.use_field(field)

                    try:
                        if not fresh:
                            await start(item["reveal"])
                        problem = await browser.trouble_from(use)
                        # Filters may change the query. Another page means starting again.
                        fresh = not problem and browser.kind_of(
                            browser.page.url if browser.page else "") == browser.kind_of(url)
                    except (PlaywrightError, ScenarioBlocked, StaleFormError) as exc:
                        if browser_crashed(exc):
                            raise
                        fresh = False
                        continue
                    if used:
                        self.used.add((url, field.label))
                    if problem:
                        found.append(self._observation(
                            "inputs", "field-breaks-page", f"the field {field.label}", viewport, problem))
            for item in broken:
                ref = ControlRef.model_validate(item["control"])
                try:
                    await start([])
                    problem = await browser.trouble_from(
                        lambda ref=ref: browser.open_control(ref, f"{name}:again:{ref.name}"))
                except (PlaywrightError, ScenarioBlocked) as exc:
                    if browser_crashed(exc):
                        raise
                    continue
                if problem:
                    found.append(self._observation(
                        "inputs", "action-breaks-page", f"the {ref.role} {ref.name}", viewport, problem))
        finally:
            with suppress(PlaywrightError):
                await browser.leave_page()
            browser.block_writes = False
        safe = browser.safe_url(url) or browser.url
        return [item.model_copy(update={"page_url": safe}) for item in found]

    def _reserve(self, groups: dict[str, list[AuditObservation]]) -> None:
        """Stop collecting while enough budget remains to verify what was already collected."""
        meter = self.browser.meter
        replays = len({(items[0].page_url, items[0].viewport) for items in groups.values()})
        needed = REPLAY_TOOLS * (replays * meter.budget.max_verification_attempts + 1)
        if meter.budget.max_tools - meter.tools < needed:
            raise BudgetExceeded("Audit stopped early to reserve verification budget")
        if meter.remaining_seconds < MIN_SECONDS:
            raise BudgetExceeded("Audit stopped early: runtime budget nearly exhausted")

    async def run(
        self, pages: list[str], limit: int, helpers: list[BrowserRuntime] | None = None,
    ) -> tuple[list[Finding], dict]:
        groups: dict[str, list[AuditObservation]] = {}
        origins: dict[str, str] = {}
        skipped: list[str] = []
        audited: list[str] = []
        screenshots: dict[str, str] = {}
        status, reason = "completed", None
        jobs = deque((index, url, viewport, supported & self.checks)
                     for index, url in enumerate(pages)
                     for viewport, supported in VIEWPORT_CHECKS.items() if supported & self.checks)
        remaining = Counter(index for index, *_ in jobs)
        stopped: list[str] = []

        async def work(auditor: Auditor) -> None:
            while jobs and not stopped:
                index, url, viewport, checks = jobs.popleft()
                page_url, shot = self.browser.safe_url(url) or url, f"audit-{index}-{viewport}.png"
                try:
                    if self.cancelled():
                        raise BudgetExceeded("Audit cancelled")
                    self._reserve(groups)
                    items = await auditor.observe(url, viewport, checks, shot.removesuffix(".png"))
                except BudgetExceeded as exc:
                    stopped.append(str(exc))
                    return
                except (PlaywrightError, PolicyError) as exc:
                    skipped.append(f"{page_url} ({viewport}): {type(exc).__name__}")
                else:
                    screenshots.setdefault(page_url, shot)
                    self.emit("page_captured", {
                        "page_url": page_url, "viewport": viewport, "screenshot": shot,
                    })
                    for item in items:
                        key = observation_key(item)
                        groups.setdefault(key, []).append(item)
                        origins.setdefault(key, url)
                        self.emit("audit_observation", item.model_dump())
                self.axe_version = self.axe_version or auditor.axe_version
                remaining[index] -= 1
                if not remaining[index]:
                    audited.append(page_url)

        await asyncio.gather(work(self), *(work(self.beside(item)) for item in helpers or []))
        if stopped:
            status, reason = "partial", stopped[0]
        # A page that is only reachable through a broken link is the same defect as the link.
        broken = {items[0].target for items in groups.values() if items[0].rule == "broken-link"}
        groups = {key: items for key, items in groups.items()
                  if items[0].rule != "page-http-error" or items[0].target not in broken}
        kept = dict(list(groups.items())[:max(0, limit)])
        if len(kept) < len(groups):
            status, reason = "partial", "Candidate finding limit reached"
        attempts, reproduced, evidence, verify_error = await self._verify(kept, origins)
        findings = [
            self._finding(key, items, attempts[key], reproduced[key], evidence[key]).model_copy(
                update={"video_file": self.videos.get(key)})
            for key, items in kept.items()
        ]
        for finding in findings:
            self.emit("finding", finding.model_dump())
        return findings, {
            "status": "partial" if verify_error else status,
            "reason": verify_error or reason,
            "checks": sorted(self.checks),
            "viewports": {name: list(size) for name, size in VIEWPORTS.items()
                          if VIEWPORT_CHECKS[name] & self.checks},
            "pages_audited": audited,
            "pages_skipped": skipped,
            "screenshots": screenshots,
            "observations": sum(len(items) for items in groups.values()),
            "distinct_candidates": len(groups),
            "links_checked": len(self.link_status),
            "fields_found": len(self.found.get("fields", [])),
            "fields_used": len(self.used),
            "performance": list(self.speed.values()),
            "axe_version": self.axe_version,
            "scope": "Chromium only. Automated checks do not establish accessibility compliance.",
        }

    async def _verify(
        self, groups: dict[str, list[AuditObservation]], origins: dict[str, str],
    ) -> tuple[dict[str, int], dict[str, int], dict[str, list[AuditObservation]], str | None]:
        attempts = dict.fromkeys(groups, 0)
        reproduced = dict.fromkeys(groups, 0)
        evidence: dict[str, list[AuditObservation]] = {key: [] for key in groups}
        targets: dict[tuple[str, str], list[str]] = {}
        for key, items in groups.items():
            targets.setdefault((origins[key], items[0].viewport), []).append(key)
        try:
            for attempt in range(self.browser.meter.budget.max_verification_attempts):
                # Links must be requested again rather than answered from the first observation.
                self.link_status = {}
                for number, ((url, viewport), keys) in enumerate(targets.items()):
                    if self.cancelled():
                        return attempts, reproduced, evidence, "Audit cancelled"
                    checks = cast(set[AuditCheck], {groups[key][0].check for key in keys})
                    name = f"audit-verification-{attempt}-{number}"
                    # Recording takes time of its own, which would count as slowness of the page.
                    video = (f"{name}.webm" if checks & VISIBLE and "performance" not in checks
                             else None)
                    try:
                        replay = await self.observe(url, viewport, checks, name, record=video)
                    except (PlaywrightError, PolicyError):
                        continue
                    seen = {observation_key(item): item for item in replay}
                    for key in keys:
                        attempts[key] += 1
                        if key in seen:
                            reproduced[key] += 1
                            evidence[key].append(seen[key])
                            if video and groups[key][0].check in VISIBLE:
                                self.videos[key] = video
        except BudgetExceeded as exc:
            return attempts, reproduced, evidence, str(exc)
        return attempts, reproduced, evidence, None

    @staticmethod
    def _finding(
        key: str, items: list[AuditObservation], attempts: int, reproduced: int,
        replays: list[AuditObservation],
    ) -> Finding:
        first = items[0]
        if first.check == "accessibility":
            severity = AXE_SEVERITY.get(first.impact or "", "low")
            grounded, title = True, f"Accessibility: {first.detail.split('. ')[0]}"
            expected = "The page satisfies this automated WCAG A/AA rule"
            source = f"axe-core rule {first.rule}"
        else:
            severity, grounded, title, expected, source = RULES[first.rule]
            title = f"{title}: {first.target}"
        if first.rule == "horizontal-overflow" and first.viewport != "mobile":
            severity = "low"
        status, confidence, reproduction = classify_reproduction(attempts, reproduced, grounded)
        width, height = VIEWPORTS[first.viewport]
        return Finding(
            id=key, title=title[:200], status=status, severity=severity, confidence=confidence,
            expected=expected, actual=first.detail, source=source,
            expectation_source=f"audit_{first.check}", page_url=first.page_url,
            category=first.check, viewport=first.viewport,
            affected_pages=list(dict.fromkeys(item.page_url for item in items)),
            reproduction_steps=[
                f"Open {first.page_url} in Chromium at {width}x{height}",
                (STEPS.get(first.rule) or STEPS[first.check]).format(rule=first.rule, target=first.target),
            ],
            verification={"attempts": attempts, "reproduced": bool(reproduced),
                          "reproductions": reproduced, "classification": reproduction},
            evidence=[first, *replays],
        )
