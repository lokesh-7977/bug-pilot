"""Tests of a search box and of the list that it belongs to, without a model.

The expected result comes from an approved requirement, from the list itself (a cleared search shows
what it showed before), or from a rule that holds everywhere (no input causes a server error). When
none of these says what is right, the result is an observation and never a defect."""
import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import pairwise
from urllib.parse import unquote_plus, urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Request, Route

from bugpilot_core.browser import BrowserRuntime
from bugpilot_core.cases import BrowserSpec, BrowserStep, Target
from bugpilot_core.contracts import AuditObservation, ControlRef, FieldInfo, Finding, Outcome
from bugpilot_core.environments import relative
from bugpilot_core.findings import Severity, classify_reproduction
from bugpilot_core.page_scripts import CONTROL_SELECTOR, LOADING, RESULTS
from bugpilot_core.reliability import ScenarioBlocked, StaleFormError, browser_crashed, digest
from bugpilot_core.security import redact_text

NOWHERE = "qa-no-such-record-987"
LITERALS = ["DELETE FROM example_records", "DROP TABLE example_records"]
UNICODE = "Ünïcode 測試 ‘%_*(["
# A typing person causes requests with a short wait between them. Results may need longer.
QUIET_SECONDS, ANSWER_SECONDS = 0.45, 8.0
STALE_SECONDS = 1.5
DATABASE_ERROR = re.compile(
    r"sql syntax|syntax error (?:at|near)|sqlstate|psycopg|ora-\d{5}|unterminated quoted|"
    r"sqlite_error|mysql_fetch|unclosed quotation", re.I)
NAMES = re.compile(r"\b(name|title|subject|reason|product|client|customer|item)\b", re.I)
NEXT_PAGE = re.compile(r"^\W*(go to )?next( page)?\W*$", re.I)

# What an approved requirement has to say before a test may call the opposite a defect.
RULES: dict[str, str] = {
    "name": r"search.{0,80}\b(by|on|for)\b.{0,40}\b(name|title|text|code)\b|find.{0,40}by name",
    "partial": r"search.{0,120}\b(partial|substring|part of|contains|containing)\b",
    "case": r"case.?insensitive|ignor\w* (?:the )?(?:upper|letter|case)|"
            r"(?:upper|capital).{0,30}(?:lower|small).{0,60}(?:same|no difference|ignored)",
    "trim": r"\btrim|(?:leading|trailing|surrounding|extra) (?:and trailing )?(?:white)?spaces?",
    "clear": r"(?:empty|clear\w*).{0,60}\b(?:all|every|full|complete)\b",
    "message": r"(?:no (?:results?|match\w*|records?)|nothing (?:found|matches)).{0,80}"
               r"\b(?:message|says|shown?|state|text|displayed?)\b|message.{0,60}no (?:results?|match)",
}


@dataclass
class Check:
    id: str
    title: str
    category: str
    action: str
    value: str
    expected: str
    run: Callable[[], Awaitable["Seen"]]


@dataclass
class Seen:
    """What one test saw. `grounded` is False where only a person can say that it is wrong."""
    status: str
    actual: str
    title: str = ""
    severity: Severity = "medium"
    grounded: bool = True


def rules_from(requirements: list[dict]) -> dict[str, dict]:
    """The approved requirements that say how a search behaves."""
    found: dict[str, dict] = {}
    for item in requirements:
        text = f"{item.get('title', '')}. {item.get('text', '')}"
        for name, pattern in RULES.items():
            if name not in found and re.search(r"search|filter|list", text, re.I) and re.search(
                    pattern, text, re.I | re.S):
                found[name] = item
    return found


def number(text: str) -> float | None:
    plain = re.sub(r"[₹$€£,%\s]", "", text)
    return float(plain) if re.fullmatch(r"-?\d+(\.\d+)?", plain) else None


def ordered(values: list, same: Callable = lambda value: value) -> bool:
    keys = [same(value) for value in values]
    return (all(a <= b for a, b in pairwise(keys)) or all(a >= b for a, b in pairwise(keys)))


class SearchTests:
    """All tests of one search box. Every test starts with a freshly loaded page."""

    def __init__(self, browser: BrowserRuntime, page_url: str, reveal: list[dict], field: FieldInfo,
                 requirements: list[dict] | None = None):
        self.browser, self.page_url, self.field = browser, page_url, field
        self.reveal = [ControlRef.model_validate(ref) for ref in reveal]
        self.rules = rules_from(requirements or [])
        self.baseline: dict = {}
        self.known: str | None = None
        self.enter = False
        self.opened = 0
        self.box: Locator | None = None
        self.requests: list[Request] = []
        self.waiting: set[Request] = set()
        self.checks: list[Check] = []
        self.omitted: dict[str, str] = {}
        self.word = self.full = ""

    # Reading and typing

    def _asked(self, request: Request) -> None:
        if request.resource_type in {"xhr", "fetch", "document"}:
            self.requests.append(request)
            self.waiting.add(request)

    async def open(self, record: str | None = None) -> None:
        browser = self.browser
        await browser.reset(self.page_url, keep=record)
        browser.block_writes = True
        assert browser.page
        page = browser.page
        self.requests, self.waiting = [], set()
        page.on("request", self._asked)
        page.on("requestfinished", self.waiting.discard)
        page.on("requestfailed", self.waiting.discard)
        self.opened += 1
        for ref in self.reveal:
            await browser.open_control(ref, f"search:{self.page_url}:{self.opened}")
        found = next((item for item, _ in await browser.free_fields()
                      if (item.label, item.kind) == (self.field.label, self.field.kind)), None)
        if found is None:
            raise StaleFormError("The search box is no longer on the page")
        self.box = page.locator("html").locator(CONTROL_SELECTOR).nth(found.control_indices[0])
        await self.steady()

    async def read(self) -> dict:
        assert self.browser.page
        return await self.browser.page.evaluate(RESULTS, self.known)

    async def steady(self, seconds: float = ANSWER_SECONDS) -> dict:
        """The list after it stopped changing, with no request under way."""
        assert self.browser.page
        began = time.monotonic()
        await asyncio.sleep(QUIET_SECONDS)
        last, quiet = await self.read(), 0
        while time.monotonic() - began < seconds and quiet < 2:
            await asyncio.sleep(0.2)
            now = await self.read()
            same = now["rows"] == last["rows"] and now["messages"] == last["messages"]
            busy = bool(self.waiting) or bool(await self.browser.page.evaluate(LOADING))
            quiet, last = quiet + 1 if same and not busy else 0, now
        return last

    async def ask(self, text: str, wait: bool = True) -> dict:
        assert self.box
        self.browser.meter.tool("fill")
        await self.browser.point(self.box)
        await self.box.fill(text)
        if self.enter:
            await self.box.press("Enter")
        return await self.steady() if wait else {}

    @staticmethod
    def keys(seen: dict) -> list[str]:
        return [row["key"] or row["text"] for row in seen["rows"]]

    def shows(self, seen: dict, text: str) -> bool:
        return any(text.casefold() in row["text"].casefold() for row in seen["rows"])

    @staticmethod
    def told(seen: dict) -> str:
        rows = len(seen["rows"])
        first = f", first: {seen['rows'][0]['text'][:80]}" if rows else ""
        message = f". The page says: {seen['messages'][0]}" if seen["messages"] and not rows else ""
        return f"{rows} record{'' if rows == 1 else 's'} shown{first}{message}"

    # Planning

    async def prepare(self) -> str:
        """Look at the list and plan the tests. Returns why there is nothing to test, or nothing."""
        await self.open()
        self.baseline = await self.read()
        self.known = self.baseline["sign"] or None
        if not self.baseline["rows"]:
            return "The list next to this search box is empty, so no result can be judged"
        self._choose_words()
        if not self.word:
            return "The list shows no text that could be searched for"
        # Find out whether the search reacts to typing or to the Enter key.
        before, asked = self.keys(self.baseline), len(self.requests)
        typed = await self.ask(NOWHERE)
        if self.keys(typed) == before and len(self.requests) == asked:
            assert self.box
            await self.box.press("Enter")
            entered = await self.steady()
            self.enter = self.keys(entered) != before or len(self.requests) != asked
            if (self.browser.page and self.browser.kind_of(self.browser.page.url)
                    != self.browser.kind_of(self.page_url)):
                return "This search opens another page, and BugPilot does not judge that yet"
        await self.open()  # The search box is empty again, also where clearing it does not work.
        await self._plan()
        return ""

    def _choose_words(self) -> None:
        rows, columns = self.baseline["rows"], self.baseline["columns"]
        order = sorted(range(max(len(row["cells"]) for row in rows)), key=lambda index: (
            not (index < len(columns) and NAMES.search(columns[index])), index))
        for index in order:
            for row in rows:
                cell = row["cells"][index] if index < len(row["cells"]) else ""
                words = re.findall(r"[^\W\d_]{4,}", cell)
                if words and len(cell) <= 80:
                    self.full, self.word = cell, words[0]
                    return

    async def _plan(self) -> None:
        add = self._add
        add("exact", "Full text of a record", "positive", "Search", self.full,
            "The record with this text is shown", self._exact)
        add("partial", "Part of a text", "positive", "Search", self.word,
            "Records that contain this word are shown", self._partial)
        add("case", "Other upper and lower case", "boundary", "Search", self.word.upper(),
            "The same records as in lower case", self._case)
        add("spaces", "Spaces around the text", "boundary", "Search", f"  {self.word}  ",
            "The same records as without the spaces", self._spaces)
        add("nonsense", "Text that no record has", "negative", "Search", NOWHERE,
            "No record is shown, and the page says so", self._nonsense)
        add("clear", "Clear the search", "recovery", "Search, then clear", f"{self.word} → (empty)",
            "The list is as it was before the search", self._clear)
        quoted = next((match[0] for row in self.baseline["rows"]
                       if (match := re.search(r"\w+['’]\w+", row["text"]))), "")
        add("apostrophe", "A name with an apostrophe", "security", "Search", quoted or "O'Connor",
            "The name is searched for like any other text, without an error",
            lambda: self._harmless(quoted or "O'Connor", quoted))
        for number_, text in enumerate(LITERALS, 1):
            add(f"query_words_{number_}", "Words of a query language as plain text", "security",
                "Search", text, "Treated as text: no error, and the list is unchanged afterwards",
                lambda text=text: self._harmless(text))
        add("unicode", "Accents, other alphabets and signs", "boundary", "Search", UNICODE,
            "Treated as text, without an error", lambda: self._harmless(UNICODE))
        limit = self.field.max_length if 0 < self.field.max_length <= 2000 else 300
        add("long", f"A text of {limit} characters", "boundary", "Search", "q" * limit,
            "Treated as text, without an error", lambda: self._harmless("q" * limit))
        add("race", "Type on before the first answer arrives", "race",
            "Search twice quickly, and delay the first answer", f"{self.word[:2]} → {self.word}",
            "The answer to the last text stays, whichever answer arrives last", self._race)
        add("offline", "The search service cannot be reached", "error",
            "Break the request, then search again", self.word,
            "The page does not break, and the next search works", self._offline)
        add("typo", "A typing mistake", "exploratory", "Search",
            self.word[:1] + self.word[2:3] + self.word[1:2] + self.word[3:],
            "Nobody said whether similar texts should match", self._typo)
        await self._plan_list()
        for category, reason in {
            "duplicates": "A search box keeps nothing, so nothing can be entered twice",
            "permission": "Needs a second login with fewer rights",
            "missing": "An empty search is covered by clearing it",
        }.items():
            self.omitted[category] = reason

    async def _plan_list(self) -> None:
        """Sorting, pages and filters of the same list."""
        for index, name in enumerate(self.baseline["columns"]):
            values = [row["cells"][index] for row in self.baseline["rows"] if index < len(row["cells"])]
            header = self._header(index)
            if len(set(values)) < 2 or not await header.count() or len(
                    [item for item in self.checks if item.id.startswith("sort")]) >= 3:
                continue
            self._add(f"sort_{index}", f"Sort by {name}", "positive", "Sort", name,
                      "The records are in the order of this column",
                      lambda index=index, name=name: self._sort(index, name))
        if await self._next_page().count():
            self._add("pages", "Go to the next page", "positive", "Open the next page", "page 2",
                      "No record is on two pages", self._pages)
        for item, _ in await self.browser.free_fields():
            if item.kind != "select" or len([c for c in self.checks if c.id.startswith("filter")]) >= 3:
                continue
            column = next((i for i, name in enumerate(self.baseline["columns"])
                           if name and name.casefold() == item.label.casefold().rstrip(" :*")), None)
            if column is None:
                continue
            values = {row["cells"][column] for row in self.baseline["rows"] if column < len(row["cells"])}
            option = next((text for text in item.options if text in values), None)
            if option and len(values) > 1:
                self._add(f"filter_{item.index}", f"Filter by {item.label}", "positive", "Filter",
                          option, f"Every record has {option} in the column {item.label}",
                          lambda item=item, option=option, column=column: self._filter(
                              item, option, column))

    def _add(self, id: str, title: str, category: str, action: str, value: str, expected: str,
             run: Callable[[], Awaitable[Seen]]) -> None:
        self.checks.append(Check(id, title, category, action, value, expected, run))

    def _header(self, index: int) -> Locator:
        assert self.browser.page
        return self.browser.page.locator(
            "table:visible th, [role=table]:visible [role=columnheader], "
            "[role=grid]:visible [role=columnheader]").nth(index).locator("button")

    def _next_page(self) -> Locator:
        assert self.browser.page
        return self.browser.page.get_by_role("button", name=NEXT_PAGE, disabled=False).filter(
            visible=True)

    def oracle(self, check: Check) -> str:
        """Where the expected result of a test comes from."""
        rule = {"exact": "name", "partial": "partial", "case": "case", "spaces": "trim",
                "nonsense": "message", "clear": "clear"}.get(check.id)
        if rule and rule in self.rules:
            item = self.rules[rule]
            return f"{item.get('key', 'Requirement')} version {item.get('version', 1)}: {item['title']}"
        if check.id == "clear" or check.id.startswith(("sort", "pages", "filter")) or check.id == "race":
            return "The list itself, as it was shown before"
        if check.id in {"apostrophe", "unicode", "long", "offline"} or check.id.startswith("query"):
            return "No input causes a server error or a script error"
        return "No approved requirement. The result is only an observation"

    # The tests

    async def _exact(self) -> Seen:
        seen = await self.ask(self.full)
        if self.shows(seen, self.full):
            return Seen("passed", self.told(seen))
        return Seen("failed", f"The record is missing: {self.told(seen)}",
                    "The search does not find a record by the text that the list shows",
                    "high", "name" in self.rules)

    async def _partial(self) -> Seen:
        seen = await self.ask(self.word)
        if self.shows(seen, self.word):
            return Seen("passed", self.told(seen))
        return self._unless_rule("partial", seen, "The search does not find a part of a text")

    def _unless_rule(self, rule: str, seen: dict, title: str) -> Seen:
        if rule in self.rules:
            return Seen("failed", self.told(seen), title, "medium")
        return Seen("observation", f"{title}. No approved requirement says otherwise. {self.told(seen)}")

    async def _same_as(self, other: str, rule: str, title: str) -> Seen:
        plain = await self.ask(self.word)
        if not plain["rows"]:
            return Seen("inconclusive", "The plain search shows nothing, so there is nothing to compare")
        seen = await self.ask(other)
        if sorted(self.keys(seen)) == sorted(self.keys(plain)):
            return Seen("passed", self.told(seen))
        return self._unless_rule(rule, seen, title)

    async def _case(self) -> Seen:
        # Compare two spellings of which at most one is what the record has.
        seen = await self.ask(self.word.upper())
        lower = await self.ask(self.word.lower())
        plain = await self.ask(self.word)
        if not plain["rows"]:
            return Seen("inconclusive", "The plain search shows nothing, so there is nothing to compare")
        wanted = sorted(self.keys(plain))
        for found in (seen, lower):
            if sorted(self.keys(found)) != wanted:
                return self._unless_rule(
                    "case", found, "The search tells upper and lower case apart")
        return Seen("passed", self.told(seen))

    async def _spaces(self) -> Seen:
        return await self._same_as(
            f"  {self.word}  ", "trim", "Spaces around the text change the search result")

    async def _nonsense(self) -> Seen:
        seen = await self.ask(NOWHERE)
        if seen["rows"]:
            if self.keys(seen) == self.keys(self.baseline):
                return Seen("failed", f"The list did not change: {self.told(seen)}",
                            "The search has no effect on the list", "high", False)
            return Seen("failed", self.told(seen),
                        "The search shows records that do not contain the text", "medium", False)
        new = [text for text in seen["messages"] if text not in self.baseline["messages"]]
        if new:
            return Seen("passed", f"No record shown. The page says: {new[0]}")
        return self._unless_rule("message", seen, "An empty result is shown without any message")

    async def _clear(self) -> Seen:
        before = self.keys(await self.read())
        changed = self.keys(await self.ask(NOWHERE)) != before
        seen = await self.ask("")
        if self.keys(seen) == before:
            return (Seen("passed", self.told(seen)) if changed else
                    Seen("inconclusive", "The search did not change the list in the first place"))
        return Seen("failed", f"Before: {len(before)} records. After clearing: {self.told(seen)}",
                    "The full list does not come back after the search is cleared", "medium")

    async def _harmless(self, text: str, existing: str = "") -> Seen:
        before = self.keys(await self.read())
        problem = await self.browser.trouble_from(lambda: self.ask(text))
        seen = await self.read()
        leaked = DATABASE_ERROR.search(seen["text"])
        if problem or leaked:
            return Seen("failed", problem or f"The page shows a database message: {leaked[0]}"
                        if leaked else problem, "A search text causes an error", "high")
        if existing and not self.shows(seen, existing):
            return Seen("failed", f"The list has a record with this name. {self.told(seen)}",
                        "The search does not find a name with an apostrophe", "medium", False)
        after = self.keys(await self.ask(""))
        if after != before:
            # Clearing has its own test. Only a new page says whether the data changed.
            await self.open()
            if self.keys(await self.read()) != before:
                return Seen("inconclusive", "The list is different after this search. "
                                            "Other people may have changed it meanwhile")
        return Seen("passed", self.told(seen))

    async def _race(self) -> Seen:
        wanted = self.keys(await self.ask(self.word))
        await self.ask("")
        short, held = self.word[:2], []

        async def hold_first(route: Route) -> bool:
            request = route.request
            address = unquote_plus(request.url + (request.post_data or "")).casefold()
            if held or self.word.casefold() in address or short.casefold() not in address or (
                    request.resource_type not in {"xhr", "fetch"}):
                return False
            held.append(request)
            answer = await route.fetch()
            await asyncio.sleep(STALE_SECONDS)
            await route.fulfill(response=answer)
            return True

        self.browser.fault = hold_first
        await self.ask(short, wait=False)
        for _ in range(20):  # The page may wait a little before it asks the server.
            if held:
                break
            await asyncio.sleep(0.1)
        if not held:
            self.browser.fault = None
            return Seen("inconclusive", "Typing sends no request, so no answer can arrive too late")
        assert self.box
        await self.box.fill(self.word)
        await asyncio.sleep(STALE_SECONDS + 0.7)
        seen = await self.steady()
        self.browser.fault = None
        if self.keys(seen) == wanted:
            return Seen("passed", f"The late answer was ignored. {self.told(seen)}")
        return Seen("failed", f"The box says “{self.word}”, but the list belongs to “{short}”: "
                              f"{self.told(seen)}",
                    "An old answer replaces the newest search result", "high")

    async def _offline(self) -> Seen:
        wanted = self.keys(await self.ask(self.word))
        await self.ask("")
        broken: list[str] = []

        async def cut(route: Route) -> bool:
            if route.request.resource_type not in {"xhr", "fetch"}:
                return False
            broken.append(route.request.url)
            await route.abort("connectionfailed")
            return True

        before = set((await self.read())["problems"])
        self.browser.fault = cut
        problem = await self.browser.trouble_from(lambda: self.ask(self.word))
        during = await self.read()
        self.browser.fault = None
        if not broken:
            return Seen("inconclusive", "This search does not need the server")
        await self.ask("")
        after = self.keys(await self.ask(self.word))
        if after != wanted:
            return Seen("failed", "After the connection was back, the same search showed "
                                  f"{len(after)} instead of {len(wanted)} records",
                        "The search does not work again after a lost connection", "medium")
        if problem:
            return Seen("observation", f"The page reported a script error while it was offline: {problem}")
        told = [text for text in during["problems"] if text not in before]
        return Seen("passed" if told else "observation",
                    f"The next search works. Meanwhile the page said: {told[0][:150]}" if told else
                    "The next search works, but the page said nothing while it was offline")

    async def _typo(self) -> Seen:
        mistake = self.word[:1] + self.word[2:3] + self.word[1:2] + self.word[3:]
        return Seen("observation", self.told(await self.ask(mistake)))

    async def _sort(self, index: int, name: str) -> Seen:
        header = self._header(index)
        self.browser.meter.tool("open_control")
        await self.browser.point(header)
        await header.click(timeout=3000)
        seen = await self.steady()
        values = [row["cells"][index] for row in seen["rows"] if index < len(row["cells"])]
        values = [value for value in values if value]
        numbers = [number(value) for value in values]
        shown = ", ".join(values[:8])
        if len(values) < 2:
            return Seen("inconclusive", "Too few values to see an order")
        if all(item is not None for item in numbers):
            if ordered(numbers):
                return Seen("passed", shown)
            if ordered(values):
                return Seen("failed", shown, f"{name} is sorted as text instead of as numbers")
            return Seen("failed", shown, f"Sorting by {name} gives no order", "medium", False)
        if ordered(values) or ordered(values, str.casefold) or ordered(
                values, lambda value: re.sub(r"\W", "", value).casefold()):
            return Seen("passed", shown)
        return Seen("observation", f"BugPilot cannot tell which order this is: {shown}")

    async def _pages(self) -> Seen:
        first = await self.read()
        button = self._next_page().first
        self.browser.meter.tool("open_control")
        await self.browser.point(button)
        await button.click(timeout=3000)
        second = await self.steady()
        if self.keys(first) == self.keys(second) or not second["rows"]:
            return Seen("failed", self.told(second), "The next page shows no other records",
                        "medium", False)
        # Two different records may look the same. Only an address tells them apart for sure.
        sure = all(row["key"] for row in [*first["rows"], *second["rows"]])
        twice = [key for key in self.keys(second) if key in self.keys(first)]
        if twice:
            return Seen("failed", f"On both pages: {twice[0][:120]}",
                        "The next page repeats records of the page before", "medium", sure)
        return Seen("passed", f"{len(first['rows'])} records, then {len(second['rows'])} others")

    async def _filter(self, field: FieldInfo, option: str, column: int) -> Seen:
        assert self.browser.page
        target = self.browser.page.locator("html").locator(CONTROL_SELECTOR).nth(
            field.control_indices[0])
        self.browser.meter.tool("fill")
        await self.browser.point(target)
        await target.select_option(option)
        seen = await self.steady()
        values = [row["cells"][column] for row in seen["rows"] if column < len(row["cells"])]
        wrong = [value for value in values if value != option]
        if wrong:
            return Seen("failed", f"{field.label} is set to {option}, but records with "
                                  f"{wrong[0]} are shown",
                        f"The filter {field.label} does not limit the list", "medium")
        if not values:
            return Seen("failed", "No record is shown, although the list had some with this value",
                        f"The filter {field.label} hides records that match", "medium")
        return Seen("passed", f"{len(values)} records, all with {option}")

    # Running, repeating and reporting

    async def run(self, check: Check, name: str) -> tuple[Seen, Finding | None, str]:
        """One test. A suspected defect is repeated at once on a new page before it is reported."""
        seen, shot = await self._once(check, name)
        if seen.status != "failed":
            return seen, None, shot
        attempts = reproduced = 0
        video: str | None = None
        evidence: list[Outcome | AuditObservation] = [self._observation(check, seen, shot)]
        page_url = self.browser.safe_url(self.page_url) or self.browser.url
        for attempt in range(self.browser.meter.budget.max_verification_attempts):
            replay = f"{name}-verification-{attempt + 1}"
            again, picture = await self._once(check, replay, record=f"{replay}.webm")
            if again.status in {"inconclusive", "blocked"}:
                continue
            attempts += 1
            if again.status == "failed" and again.title == seen.title:
                reproduced += 1
                video = f"{replay}.webm"
                evidence.append(self._observation(check, again, picture))
        status, confidence, kind = classify_reproduction(attempts, reproduced, seen.grounded)
        spec = self._spec(check)
        finding = Finding(
            id=digest(["search", self.browser.kind_of(self.page_url), self.field.label, check.id]),
            title=f"{seen.title} ({self.field.label})"[:200], status=status, severity=seen.severity,
            confidence=confidence, expected=check.expected, actual=redact_text(seen.actual, 600),
            source=self.oracle(check), category="search", page_url=page_url,
            expectation_source="search_consistency" if seen.grounded else "search_heuristic",
            affected_pages=[page_url],
            reproduction_steps=[
                f"Open {page_url}", *(f"Open “{ref.name}”" for ref in self.reveal),
                f"{check.action}: {check.value if len(check.value) < 80 else check.title}",
                f"Compare: {check.expected}"],
            verification={"attempts": attempts, "reproduced": bool(reproduced),
                          "reproductions": reproduced, "classification": kind},
            evidence=evidence, regression_spec=spec, video_file=video,
            regression_status="generated" if spec else "not_generated")
        return seen, finding, shot

    async def _once(self, check: Check, name: str, record: str | None = None) -> tuple[Seen, str]:
        try:
            await self.open(record)
            seen = await check.run()
        except (ScenarioBlocked, StaleFormError) as exc:
            return Seen("blocked", str(exc)), ""
        except PlaywrightError as exc:
            if browser_crashed(exc):
                raise
            return Seen("blocked", f"The page did not react: {str(exc).splitlines()[0][:160]}"), ""
        finally:
            self.browser.fault = None
        return seen, await self.browser.screenshot(f"{name}.png")

    def _observation(self, check: Check, seen: Seen, shot: str) -> AuditObservation:
        address = self.browser.safe_url(self.page_url) or self.browser.url
        return AuditObservation(check="search", rule=check.id, target=self.field.label[:400],
                                page_url=address, viewport="desktop",
                                detail=redact_text(seen.actual, 600), screenshot=shot)

    def _spec(self, check: Check) -> dict | None:
        """A saved test for the defect, where the steps of saved tests can express it."""
        if self.reveal:
            return None
        box = Target(css="input[type=search]") if self.field.kind == "search" else (
            Target(placeholder=self.field.placeholder) if self.field.placeholder
            else Target(label=self.field.label))
        row = Target(text=self.full)
        typed = {"exact": self.full, "partial": self.word, "case": self.word.upper(),
                 "spaces": f"  {self.word}  ", "apostrophe": check.value, "unicode": UNICODE,
                 "nonsense": NOWHERE, "clear": NOWHERE}.get(check.id)
        if typed is None:
            return None

        def search(text: str) -> list[BrowserStep]:
            enter = [BrowserStep(action="press", target=box, value="Enter")] if self.enter else []
            return [BrowserStep(action="fill", target=box, value=text), *enter]

        shown = BrowserStep(action="expect_visible", target=row)
        hidden = BrowserStep(action="expect_hidden", target=row)
        steps = [shown]
        if check.id == "nonsense":
            steps += [*search(typed), hidden]
        elif check.id == "clear":
            steps += [*search(typed), hidden, *search(""), shown]
        elif check.id in {"exact", "partial", "case", "spaces"}:
            # The record has to leave the list first. Else the old list would prove nothing.
            steps += [*search(NOWHERE), hidden, *search(typed), shown]
        else:
            steps += [*search(typed), hidden, BrowserStep(action="expect_no_errors")]
        return BrowserSpec(start=relative(urlsplit(self.page_url).path or "/"), steps=steps).model_dump(
            mode="json")


def is_search(field: dict) -> bool:
    """Does this field, as the application map describes it, search a list?"""
    words = " ".join((field.get("label", ""), field.get("placeholder", "")))
    return field.get("kind") == "search" or (
        field.get("kind") == "text" and bool(re.match(r"\W*(search|find)\b", words.strip(), re.I)))
