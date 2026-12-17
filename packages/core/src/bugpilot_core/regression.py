"""Compile recorded, typed steps into a Playwright regression and execute it in isolation.

The compiler accepts only RegressionStep records captured from a real replay. Page text and
model output can appear as quoted literals, never as code.
"""
import ast
import asyncio
import os
import sys
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Literal

from bugpilot_core.assertions import NEGATIVE_STATUS, POSITIVE_STATUS, REJECTION_SIGNAL
from bugpilot_core.contracts import RegressionStep
from bugpilot_core.page_scripts import CALENDAR_DAYS, CONTROL_SELECTOR, SUBMIT_SELECTOR, UNMARKED

ACCEPTED_MESSAGE = "Invalid input accepted"
# The child process never receives provider keys, API tokens or database credentials.
SAFE_ENVIRONMENT = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "LOCALAPPDATA",
                    "LANG", "PLAYWRIGHT_BROWSERS_PATH")
RegressionStatus = Literal["failed_as_expected", "passed", "blocked"]

HEADER = '''"""Generated regression. Expected to FAIL until the observed defect is fixed.
Run only against a site you are allowed to test; it submits made-up data.
"""
import asyncio
import os
import random
import re
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright
'''

BODY = '''
TARGET = {target!r}
FIELDS = {fields!r}
SUBMIT = {submit!r}


def site(url):
    parsed = urlsplit(url)
    port = None if parsed.port in (None, 80, 443) else parsed.port
    return (parsed.hostname or "").removeprefix("www."), port


def fresh(value):
    # The same value with another ending, because many forms refuse a duplicate.
    kinds = ((str.isupper, "ABCDEFGHJKLMNPQRSTUVWXYZ"), (str.islower, "abcdefghjkmnpqrstuvwxyz"))
    return re.sub(r"[A-Za-z0-9]{{1,4}}(?=@|$)", lambda found: "".join(random.choice(
        next((letters for fits, letters in kinds if fits(char)), "123456789"))
        for char in found[0]), value, count=1)


async def gone(form):
    try:
        return form is None or not await form.is_visible()
    except Error:
        return True


async def messages(page, role):
    found = await page.locator(f"[role={{role}}]").all_inner_texts()
    return [text.strip() for text in found if text.strip()]


async def reproduce():
    async with async_playwright() as p:
        proxy = os.environ.get("BUGPILOT_PROXY")
        browser = await p.chromium.launch(
            proxy={{"server": proxy}} if proxy else None,
            args=os.environ.get("BUGPILOT_BROWSER_ARGS", "").split(),
        )
        try:
            context = await browser.new_context(service_workers="block", accept_downloads=False)

            async def scoped(route):
                request = route.request
                opens_page = request.is_navigation_request() and not request.frame.parent_frame
                if opens_page and site(request.url) != site(TARGET):
                    await route.abort()
                else:
                    await route.continue_()

            await context.route("**/*", scoped)
            await context.route_web_socket("**/*", lambda ws: ws.close())
            page = await context.new_page()
            page.set_default_timeout(5000)
            await page.goto(TARGET)
            form = {root}
            fields = form.locator(FIELDS)
            part = await form.element_handle()
            writes = []

            def answered(response):
                if (response.request.method not in ("GET", "HEAD", "OPTIONS")
                        and response.request.resource_type in ("xhr", "fetch", "document")
                        and site(response.url) == site(TARGET)):
                    writes.append(response.status)

            page.on("response", answered)
            before = set(await messages(page, "status") + await messages(page, "alert"))
{steps}
            accepted = rejected = False
            for _ in range(30):
                alerts = [t for t in await messages(page, "alert") if t not in before]
                shown = [t for t in await messages(page, "status") if t not in before] + alerts
                rejected = any(re.search({rejection!r}, t, re.I) for t in alerts) or any(
                    status in (400, 409, 413, 415, 422) for status in writes)
                accepted = not rejected and any(
                    re.search({positive!r}, t, re.I) and not re.search({negative!r}, t, re.I)
                    for t in shown
                )
                accepted = accepted or not rejected and bool(writes) and max(writes) < 400 and (
                    await gone(part))
                if accepted or rejected:
                    break
                await asyncio.sleep(0.1)
            assert not accepted, {message!r}
            invalid = await fields.evaluate_all(
                "els => els.some(e => (e.validity && !e.validity.valid)"
                " || e.getAttribute('aria-invalid') === 'true')"
            )
            assert rejected or alerts or invalid, "No rejection observed; inconclusive"
        finally:
            await browser.close()


def test_regression():
    asyncio.run(reproduce())


if __name__ == "__main__":
    test_regression()
'''


def _button(label: str) -> str:
    if not label:
        return "form.locator(SUBMIT).filter(visible=True).first"
    return f"form.get_by_role('button', name={label!r}, exact=True).filter(visible=True).first"


def _statement(step: RegressionStep) -> list[str]:
    target = (f"form.get_by_label({step.label!r}, exact=True)" if step.by_label
              else f"fields.nth({step.control_index})")
    if step.action == "open_control":
        assert step.control
        ref = step.control
        locator = (
            f"page.locator('summary').filter(has_text={ref.name!r}, visible=True)"
            if ref.role == "summary"
            else f"page.get_by_role({ref.role!r}, name={ref.name!r}, exact=True)"
        )
        return [f"await {locator}.nth({ref.nth}).click()", "await asyncio.sleep(0.2)"]
    if step.action == "advance":
        return [f"await {_button(step.label)}.click()", "await asyncio.sleep(0.25)"]
    if step.action == "submit":
        return [f"await {_button(step.label)}.click()"]
    if step.action == "set_checked":
        return [f"await {target}.set_checked({step.value == 'true'!r})"]
    if step.action == "toggle":
        return [f"if (await {target}.get_attribute('aria-checked') == 'true') != "
                f"{step.value == 'true'!r}:",
                f"    await {target}.click()"]
    if step.action == "check":
        return [f"await fields.nth({step.control_index}).check()"]
    if step.action == "select":
        return [f"await {target}.select_option({step.value!r})"]
    if step.action == "choose":
        return [f"await {target}.click()",
                f"if await {target}.evaluate(\"el => el.tagName === 'INPUT'\"):",
                f"    await {target}.fill({step.value!r})",
                f"await page.get_by_role('option', name={step.value!r}, exact=True)"
                ".filter(visible=True).first.click()"]
    if step.action == "pick_date":
        return [f"await {target}.click()",
                f"days = page.locator({CALENDAR_DAYS!r}).filter(visible=True)",
                f"await days.{'last' if step.value == 'last' else 'first'}.click()"]
    if step.action == "open_part":
        return [f"await {_button(step.label)}.click()", "await asyncio.sleep(0.3)"]
    if step.action == "upload":
        return ["from bugpilot_core.fixtures import make_file_fixture",
                f"await {target}.set_input_files("
                f"make_file_fixture({step.accept!r}, {step.multiple!r}))"]
    if step.action == "set_value":
        script = ("(element, value) => { element.value = value; "
                  "element.dispatchEvent(new Event('input', {bubbles: true})); "
                  "element.dispatchEvent(new Event('change', {bubbles: true})); }")
        return [f"await {target}.evaluate({script!r}, {step.value!r})"]
    value = f"fresh({step.value!r})" if step.unique else repr(step.value)
    return [f"await {target}.fill({value})"]


def compile_regression(
    target_url: str, form_index: int, steps: list[RegressionStep], requirement: str,
) -> str:
    indent = " " * 12
    statements = [indent + line for step in steps for line in _statement(step)]
    root = (f'page.locator("form").nth({form_index})' if form_index < UNMARKED else
            'page.locator("[role=dialog], [role=alertdialog], dialog, main, [role=main], body")'
            '.filter(visible=True).last')
    source = HEADER + BODY.format(
        target=target_url, fields=CONTROL_SELECTOR, submit=SUBMIT_SELECTOR,
        root=root, steps="\n".join(statements), rejection=REJECTION_SIGNAL, positive=POSITIVE_STATUS,
        negative=NEGATIVE_STATUS, message=f"{ACCEPTED_MESSAGE}: {requirement}",
    )
    ast.parse(source)
    return source


async def execute_regression(
    path: Path, timeout: float, proxy: str = "", browser_args: Sequence[str] = (),
) -> RegressionStatus:
    """Run the generated file once. Reproducing the defect means the test must fail."""
    environment = {name: os.environ[name] for name in SAFE_ENVIRONMENT if name in os.environ}
    if proxy:
        environment["BUGPILOT_PROXY"] = proxy
    if browser_args:
        environment["BUGPILOT_BROWSER_ARGS"] = " ".join(browser_args)
    browsers = environment.get("PLAYWRIGHT_BROWSERS_PATH")
    if browsers:
        environment["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(browsers).resolve())
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-I", str(path.resolve()), env=environment,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException as exc:
        with suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        if isinstance(exc, TimeoutError):
            return "blocked"
        raise
    if process.returncode == 0:
        return "passed"
    if b"AssertionError" in stderr and ACCEPTED_MESSAGE.encode() in stderr:
        return "failed_as_expected"
    return "blocked"
