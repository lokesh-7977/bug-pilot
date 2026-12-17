"""Run the steps of a browser test, and propose replacements for elements that moved.

Healing never touches a check: an expectation whose element is gone is a failed test.
"""
import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from PIL import Image, ImageChops
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from bugpilot_core.audit import VIEWPORTS
from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.cases import (
    DESTRUCTIVE_NAME,
    BrowserSpec,
    BrowserStep,
    Fingerprint,
    Mock,
    Target,
)
from bugpilot_core.environments import PLACEHOLDER, MissingVariable, Scope, fill, join
from bugpilot_core.fixtures import make_file_fixture
from bugpilot_core.inbox import CodeMissing, find_code, find_link, totp, wait_for_message
from bugpilot_core.page_scripts import CANDIDATES, DESCRIBE_ELEMENT
from bugpilot_core.reliability import browser_crashed
from bugpilot_core.security import PolicyError

FIND_SECONDS = 5.0
MIN_SCORE = 65
MIN_LEAD = 12
# How much each attribute says about being the same element.
WEIGHTS = {"test_id": 4, "id": 3, "field_name": 3, "label": 3, "name": 3, "placeholder": 2,
           "text": 2, "type": 1, "role": 1, "tag": 1, "container": 1}
EXACT = {"test_id", "id", "field_name", "type", "role", "tag"}
DEFAULT_DIFFERENCE = 0.02
# Shown as dots in pictures and videos. The page still receives what was typed.
CONCEAL = "el => el.style.setProperty('-webkit-text-security', 'disc', 'important')"
MARK = """el => {
  el.scrollIntoView({block: 'center'});
  el.style.setProperty('outline', '4px solid #d62839', 'important');
  el.style.setProperty('outline-offset', '3px', 'important');
}"""
STEPS_OF_ELEMENTS = {"click", "fill", "select", "check", "uncheck", "press", "wait", "choose",
                     "upload", "code"}


@dataclass
class Evidence:
    """What to keep besides the last picture."""
    video: str = "failures"
    # A trace holds everything typed and received, so tests with a login never have one.
    trace: bool = False


class StepFailed(Exception):
    def __init__(self, expected: str, actual: str):
        super().__init__(actual)
        self.expected, self.actual = expected, actual


class StepBlocked(Exception):
    pass


def locator(page: Page, target: Target) -> Locator:
    if target.test_id:
        found = page.get_by_test_id(target.test_id)
    elif target.role:
        found = (page.get_by_role(cast(Any, target.role), name=target.name, exact=True)
                 if target.name else page.get_by_role(cast(Any, target.role)))
    elif target.label:
        found = page.get_by_label(target.label, exact=True)
        if '"' not in target.label:
            # Inside its label, the options of a dropdown would count as part of the label.
            found = found.or_(page.locator(
                f'xpath=//label[normalize-space(text()[1])="{target.label}"]//select'))
    elif target.placeholder:
        found = page.get_by_placeholder(target.placeholder, exact=True)
    elif target.text:
        found = page.get_by_text(target.text, exact=True)
    else:
        found = page.locator(target.css)
    return found.nth(target.nth)


def similarity(known: Fingerprint, seen: dict) -> int:
    """0 to 100, over the attributes that were known when the test last passed."""
    total = matched = 0.0
    for name, weight in WEIGHTS.items():
        before = str(getattr(known, name)).strip().casefold()
        if not before:
            continue
        after = str(seen.get(name) or "").strip().casefold()
        total += weight
        if before == after:
            matched += weight
        elif after and name not in EXACT:
            ratio = SequenceMatcher(None, before, after).ratio()
            matched += weight * ratio if ratio >= 0.5 else 0
    return round(100 * matched / total) if total else 0


def replacement(seen: dict, position: int) -> Target:
    """Prefer what a person would recognise. The position in the page is the last resort."""
    if seen.get("test_id"):
        return Target(test_id=seen["test_id"])
    if seen.get("role") and seen.get("name"):
        return Target(role=seen["role"], name=seen["name"])
    if seen.get("label"):
        return Target(label=seen["label"])
    if seen.get("placeholder"):
        return Target(placeholder=seen["placeholder"])
    if seen.get("id"):
        return Target(css=f'[id="{seen["id"]}"]')
    return Target(css=CANDIDATES, nth=position)


def picture_difference(baseline: Path, current: Path, output: Path) -> float:
    """Percentage of pixels that clearly changed. Writes an image that marks them."""
    with Image.open(baseline) as first, Image.open(current) as second:
        before, after = first.convert("RGB"), second.convert("RGB")
    if before.size != after.size:
        size = (max(before.width, after.width), max(before.height, after.height))
        grown = []
        for image in (before, after):
            canvas = Image.new("RGB", size, "white")
            canvas.paste(image)
            grown.append(canvas)
        before, after = grown
    # Small differences come from text smoothing, not from the page.
    changed = ImageChops.difference(before, after).convert("L").point(
        [255 if value > 32 else 0 for value in range(256)])
    percent = 100 * changed.histogram()[255] / (changed.width * changed.height)
    if percent:
        marked = Image.blend(after, Image.new("RGB", after.size, "white"), 0.6)
        marked.paste((214, 40, 57), mask=changed)
        marked.save(output)
    return percent


def squeeze(text: str) -> str:
    """For comparing texts without regard to spaces and capitals."""
    return re.sub(r"\s+", " ", text).strip().casefold()


class BrowserCase:
    def __init__(
        self, runtime: BrowserRuntime, scope: Scope, baselines: Path,
        evidence: Evidence | None = None,
        person: Callable[[str], Awaitable[str]] | None = None,
    ):
        self.runtime, self.scope, self.baselines = runtime, scope, baselines
        self.evidence, self.person = evidence or Evidence("never"), person
        self.started_at = 0.0
        # Cookies and storage after the last step, for a test that signs in for other tests.
        self.signed_in: Any = None
        self.values: dict[str, str] = {}
        self.healed: list[dict] = []
        self.notes: list[str] = []
        self.pictures: list[str] = []
        # What the page said before the last action, when a later step compares with it.
        self.compares, self.before = False, ""

    def private(self, spec: BrowserSpec) -> bool:
        """Whether this test handles something that must not be kept."""
        texts = [spec.start, *(step.value for step in spec.steps)]
        return bool(self.runtime.storage_state or self.runtime.headers
                    or any(step.action in {"code", "open_link"} for step in spec.steps)
                    or any(name in self.scope.secrets for text in texts
                           for name in PLACEHOLDER.findall(text)))

    async def run(
        self, spec: BrowserSpec, name: str, values: dict[str, str] | None = None,
    ) -> dict:
        """Every run starts in a fresh browser profile."""
        trace = self.evidence.trace and not self.private(spec)
        result = await self._run(spec, name, values, trace)
        runtime = self.runtime
        if result["status"] == "passed":
            with suppress(PlaywrightError):
                self.signed_in = await runtime.context.storage_state() if runtime.context else None
        if trace:
            runtime.last_trace = None
            await runtime.save_trace(f"{name}-trace.zip")
            if runtime.last_trace:
                result["trace"] = runtime.last_trace
        keep = self.evidence.video == "always" or (
            self.evidence.video == "failures" and result["status"] != "passed")
        if video := await runtime.finish(f"{name}.webm" if keep else None):
            result["video"] = video
        if runtime.log:
            log = runtime.directory / f"{name}-log.json"
            log.write_text(json.dumps(self.scope.redact(runtime.log), ensure_ascii=False),
                           encoding="utf-8")
            result["log"] = log.name
        if runtime.mocked:
            self.notes.append("Some answers were made up by this test: "
                              f"{', '.join(sorted(runtime.mocked))}")
        for key in ("console_errors", "http_errors"):
            result[key] = self.scope.redact(result.get(key, []))
        return result

    async def _run(
        self, spec: BrowserSpec, name: str, values: dict[str, str] | None, trace: bool,
    ) -> dict:
        runtime = self.runtime
        self.values = self.scope.values() if values is None else values
        self.healed, self.notes, self.started_at = [], [], time.time()
        self.pictures = []
        self.compares = any(step.action == "expect_new_text" for step in spec.steps)
        self.before = ""
        steps: list[dict] = []
        prints: dict[int, dict] = {}
        result: dict = {}
        try:
            await runtime.reset(join(self.scope.base_url, fill(spec.start, self.values)),
                                viewport=VIEWPORTS[spec.viewport], trace=trace,
                                video=self.evidence.video != "never")
        except MissingVariable as exc:
            return {"status": "blocked", "reason": str(exc), "steps": []}
        except (PlaywrightError, PolicyError) as exc:
            if browser_crashed(exc):
                raise
            return {"status": "blocked", "steps": [],
                    "reason": f"The first page could not be opened ({type(exc).__name__})"}
        for number, step in enumerate(spec.steps):
            started = time.monotonic()
            entry = {"name": self.describe(step), "status": "passed", "asserts": step.asserts,
                     "at_ms": max(0, round((started - runtime.began) * 1000))}
            steps.append(entry)
            try:
                found = await self.step(step, number, name)
                if found:
                    prints[number] = found
            except StepFailed as exc:
                entry["status"], entry["message"] = "failed", self.scope.redact(exc.actual)
                result = {"status": "failed", "signature": f"{number}:{step.action}",
                          "expected": exc.expected, "actual": entry["message"],
                          "reason": f"Step {number + 1}: {entry['message']}"}
            except (StepBlocked, MissingVariable, PolicyError, CodeMissing) as exc:
                entry["status"], entry["message"] = "blocked", self.scope.redact(str(exc))
                result = {"status": "blocked", "reason": f"Step {number + 1}: {entry['message']}"}
            except PlaywrightError as exc:
                if browser_crashed(exc):
                    raise
                entry["status"] = "blocked"
                entry["message"] = f"The browser could not do this: {str(exc).splitlines()[0][:200]}"
                result = {"status": "blocked", "reason": f"Step {number + 1}: {entry['message']}"}
            entry["duration_ms"] = round((time.monotonic() - started) * 1000)
            if result:
                break
        with suppress(PlaywrightError):
            result["screenshot"] = await runtime.screenshot(f"{name}.png")
            if result.get("status") and not step.target.empty:
                element = locator(self.page, step.target)
                if await element.count() and await element.is_visible():
                    await element.evaluate(MARK)
                    result["marked"] = await runtime.screenshot(f"{name}-marked.png", False)
        if "status" not in result:
            checked = any(step.asserts for step in spec.steps)
            result["status"] = "passed" if checked else "inconclusive"
            if not checked:
                result["reason"] = "This test checks nothing"
        return {
            **result, "steps": steps, "healed": self.healed, "notes": self.notes,
            "pictures": self.pictures, "console_errors": runtime.console_errors[:10],
            "http_errors": runtime.http_errors[:10], "fingerprints": prints,
        }

    def describe(self, step: BrowserStep) -> str:
        where, value = step.target.describe(), self.scope.redact(step.value)
        return {
            "open": f"Open {value}", "click": f"Click {where}", "fill": f"Type “{value}” in {where}",
            "select": f"Choose “{value}” in {where}", "check": f"Tick {where}",
            "uncheck": f"Untick {where}", "press": f"Press {value} in {where}",
            "wait": f"Wait for {where}", "choose": f"Pick “{value}” from {where}",
            "upload": f"Choose a made-up {value or 'text'} file in {where}",
            "code": f"Enter the one-time code in {where}",
            "open_link": "Open the link from the message", "mock": f"Answer for the server: {value}",
            "forget_session": "Forget the login, as if it expired",
            "expect_visible": f"{where} is shown",
            "expect_hidden": f"{where} is not shown", "expect_text": f"{where} says “{value}”",
            "expect_value": f"{where} holds “{value}”", "expect_url": f"The address contains {value}",
            "expect_title": f"The page title contains “{value}”",
            "expect_count": f"{where} appears {value} times",
            "expect_no_errors": "The page reports no errors",
            "expect_new_text": f"“{value}” appears",
            "expect_screenshot": "The page looks as it did before",
        }[step.action]

    @property
    def page(self) -> Page:
        assert self.runtime.page
        return self.runtime.page

    async def find(self, step: BrowserStep, number: int) -> Locator:
        if step.target.empty:
            raise StepBlocked("This step does not say which element to use")
        found = locator(self.page, step.target)
        try:
            # Sites often hide the file field behind a button that looks better.
            await found.wait_for(state="attached" if step.action == "upload" else "visible",
                                 timeout=FIND_SECONDS * 1000)
            return found
        except PlaywrightError as exc:
            if browser_crashed(exc):
                raise
        healed = await self.heal(step, number)
        if healed is None:
            raise StepBlocked(f"{step.target.describe()} was not found on the page")
        return healed

    async def heal(self, step: BrowserStep, number: int) -> Locator | None:
        """Use a clearly matching element, and record the change for a person to approve."""
        if step.fingerprint is None:
            return None
        seen = await self.page.locator(CANDIDATES).evaluate_all(
            f"els => els.slice(0, 400).map({DESCRIBE_ELEMENT})"
        )
        ranked = sorted(((similarity(step.fingerprint, item), index)
                         for index, item in enumerate(seen) if item["visible"]), reverse=True)
        if not ranked or ranked[0][0] < MIN_SCORE:
            return None
        score, index = ranked[0]
        if len(ranked) > 1 and score - ranked[1][0] < MIN_LEAD:
            return None
        item = seen[index]
        words = f"{item['name']} {item['text']}"
        if DESTRUCTIVE_NAME.search(words) and not DESTRUCTIVE_NAME.search(step.target.describe()):
            return None
        target = replacement(item, index)
        found = locator(self.page, target)
        if not target.css and await found.count() != 1:
            target = Target(css=CANDIDATES, nth=index)
            found = locator(self.page, target)
        kept = [name.replace("_", " ") for name in WEIGHTS
                if getattr(step.fingerprint, name)
                and str(getattr(step.fingerprint, name)).casefold() == str(item.get(name)).casefold()]
        self.healed.append({
            "step": number, "before": step.target.model_dump(), "after": target.model_dump(),
            "score": score,
            "reason": f"{step.target.describe()} was not found. {target.describe()} has the same "
                      f"{', '.join(kept) or 'attributes'}",
        })
        return found

    async def step(self, step: BrowserStep, number: int, name: str) -> dict | None:
        """Do one step. Returns what its element looks like, for later healing."""
        runtime, value = self.runtime, fill(step.value, self.values)
        runtime.meter.tool("test_step")
        if step.asserts:
            await self.expect(step, value, number, name)
            return None
        if self.compares:
            self.before = await self.page_text()
        if step.action not in STEPS_OF_ELEMENTS:
            await self.without_element(step, value)
            return None
        element = await self.find(step, number)
        seen = await element.evaluate(DESCRIBE_ELEMENT)
        seen.pop("visible", None)
        await runtime.point(element)
        if step.action == "click":
            await element.click()
        elif step.action == "fill":
            if any(found in self.scope.secrets for found in PLACEHOLDER.findall(step.value)):
                await element.evaluate(CONCEAL)
            await element.fill(value)
        elif step.action == "select":
            options = await element.evaluate("el => Array.from(el.options || []).map(o => o.label)")
            # One option on each line. Fields that take several keep all of them.
            wanted = value.split("\n")
            by_label = all(item in options for item in wanted)
            await element.select_option(label=wanted if by_label else None,
                                        value=None if by_label else wanted)
        elif step.action == "choose":
            await element.click()
            if seen["tag"] in {"input", "textarea"}:
                await element.fill(value)
            await self.page.get_by_role("option", name=value, exact=True).filter(
                visible=True).first.click()
        elif step.action == "upload":
            try:
                made = make_file_fixture(value or ".txt", False)
            except ValueError as exc:
                raise StepBlocked(str(exc)) from exc
            await element.set_input_files(made)
        elif step.action == "code":
            await self.enter_code(element, value)
            return None
        elif step.action in {"check", "uncheck"}:
            await element.set_checked(step.action == "check")
        elif step.action == "press":
            await element.press(value or "Enter")
        if step.action in {"click", "press"}:
            await runtime.settle(1500)
        return seen if seen["type"] != "password" else {**seen, "text": ""}

    async def without_element(self, step: BrowserStep, value: str) -> None:
        runtime = self.runtime
        if step.action == "mock":
            try:
                # The newest answer for an address wins.
                runtime.mocks.insert(0, Mock.read(value))
            except ValueError as exc:
                raise StepBlocked(str(exc)) from exc
        elif step.action == "forget_session":
            assert runtime.context
            await runtime.context.clear_cookies()
            await self.page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
        elif step.action == "open_link":
            link = find_link(await self.message(), self.scope.base_url, value)
            self.scope.hidden.add(link)
            await runtime.goto(link)
        else:
            await runtime.goto(join(self.scope.base_url, value or "/"))

    async def message(self) -> str:
        return await wait_for_message(
            self.runtime.settings, self.scope.inbox,
            self.scope.secrets.get("mailbox_authorization"), self.values["email"], self.started_at)

    async def enter_code(self, element: Locator, source: str) -> None:
        """`authenticator:NAME` uses that secret, `person` asks for it, anything else reads mail."""
        kind, _, detail = source.partition(":")
        if kind == "authenticator":
            if detail not in self.scope.secrets:
                raise MissingVariable(detail or "the authenticator secret")
            code = totp(self.scope.secrets[detail])
        elif kind == "person":
            if self.person is None:
                raise CodeMissing("Nobody can be asked for a code here")
            code = await self.person(detail.strip() or "Enter the one-time code")
        else:
            code = find_code(await self.message())
        self.scope.hidden.add(code)
        await element.evaluate(CONCEAL)
        if await element.get_attribute("maxlength") == "1":
            # One box for each digit. The page moves to the next box itself.
            await element.press_sequentially(code, delay=30)
        else:
            await element.fill(code)

    async def expect(self, step: BrowserStep, value: str, number: int, name: str) -> None:
        wanted = self.describe(step)
        if step.action == "expect_screenshot":
            await self.compare_picture(value, number, name)
            return
        if step.action == "expect_no_errors":
            problems = [*self.runtime.page_errors,
                        *(m for m in self.runtime.http_errors if m.startswith("HTTP 5"))]
            if problems:
                raise StepFailed(wanted, problems[0])
            return
        if step.action == "expect_new_text" and not value.strip():
            raise StepBlocked("This check does not say which text to expect")
        if step.action not in {"expect_url", "expect_title", "expect_new_text"} and step.target.empty:
            raise StepBlocked("This check does not say which element to look at")
        deadline = time.monotonic() + FIND_SECONDS
        while True:
            try:
                passed, actual = await self.observe(step, value)
            except PlaywrightError as exc:
                if browser_crashed(exc):
                    raise
                passed, actual = False, "The page was still changing"
            if passed:
                return
            if time.monotonic() >= deadline:
                if step.action == "expect_new_text" and squeeze(value) in self.before:
                    raise StepBlocked(f"“{value}” was on the page before the last action, and it did "
                                      "not appear again. Choose words that only the result shows")
                raise StepFailed(wanted, actual)
            await asyncio.sleep(0.15)

    async def observe(self, step: BrowserStep, value: str) -> tuple[bool, str]:
        page, action = self.page, step.action
        if action == "expect_url":
            parsed = urlsplit(page.url)
            address = parsed.path + (f"?{parsed.query}" if parsed.query else "")
            return value in address, f"The address is {address}"
        if action == "expect_title":
            title = await page.title()
            return value in title, f"The title is “{title}”"
        if action == "expect_new_text":
            text = await self.page_text()
            return (text.count(squeeze(value)) > self.before.count(squeeze(value)),
                    f"“{value}” did not appear")
        element = locator(page, step.target)
        if action == "expect_count":
            count = await self.matches(step.target)
            return str(count) == value.strip(), f"It appears {count} times"
        shown = await element.count() > 0 and await element.is_visible()
        if action == "expect_hidden":
            return not shown, f"{step.target.describe()} is shown"
        if not shown:
            return False, f"{step.target.describe()} is not shown"
        if action == "expect_visible":
            return True, ""
        if action == "expect_value":
            current = await element.input_value()
            return current == value, f"It holds “{current}”"
        text = re.sub(r"\s+", " ", await element.inner_text()).strip()
        return re.sub(r"\s+", " ", value).strip() in text, f"It says “{text[:300]}”"

    async def page_text(self) -> str:
        return squeeze(await self.page.evaluate("() => document.body?.innerText || ''"))

    async def matches(self, target: Target) -> int:
        """How many visible elements fit the description, ignoring the chosen position."""
        count = 0
        while count < 200:
            found = locator(self.page, target.model_copy(update={"nth": count}))
            if not await found.count():
                break
            count += 1
        return count

    async def compare_picture(self, value: str, number: int, name: str) -> None:
        current = f"{name}-look-{number}.png"
        await self.page.evaluate("() => document.fonts && document.fonts.ready")
        await self.runtime.screenshot(current, full_page=False)
        self.pictures.append(current)
        baseline = self.baselines / f"{number}.png"
        if not baseline.is_file():
            baseline.parent.mkdir(parents=True, exist_ok=True)
            baseline.write_bytes((self.runtime.directory / current).read_bytes())
            self.notes.append("The first picture was saved. Later runs are compared with it")
            return
        try:
            allowed = float(value) if value else DEFAULT_DIFFERENCE
        except ValueError:
            allowed = DEFAULT_DIFFERENCE
        output = self.runtime.directory / f"{name}-difference-{number}.png"
        percent = await asyncio.to_thread(
            picture_difference, baseline, self.runtime.directory / current, output)
        if percent > allowed:
            self.pictures.append(output.name)
            raise StepFailed(f"At most {allowed}% of the page differs from the saved picture",
                             f"{percent:.2f}% of the page looks different")
