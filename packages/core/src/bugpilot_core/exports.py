"""Results and saved tests in formats that other tools read."""
import ast
import json
from xml.etree import ElementTree

from bugpilot_core.cases import AnySpec, ApiSpec, BrowserSpec, BrowserStep, FormSpec, Target
from bugpilot_core.environments import PLACEHOLDER, join
from bugpilot_core.regression import compile_regression

SIZES = {"desktop": (1280, 720), "tablet": (768, 1024), "mobile": (390, 844)}
PREAMBLE = '''"""{title}

Exported from BugPilot. Set BASE_URL to the site, and one environment variable for each {{{{name}}}}
used below. Needs: pip install pytest {packages}
"""
import os
import re

{imports}

BASE_URL = os.environ.get("BASE_URL", {base!r}).rstrip("/")


def fill(value):
    return re.sub(r"\\{{\\{{\\s*(\\w+)\\s*\\}}\\}}", lambda m: os.environ[m[1]], value)


def test_saved_case():
'''


def junit(name: str, rows: list[dict]) -> str:
    """One testcase per saved test. Blocked and inconclusive tests are errors, not failures."""
    failures = sum(row["status"] == "failed" for row in rows)
    errors = sum(row["status"] in {"blocked", "inconclusive"} for row in rows)
    suite = ElementTree.Element("testsuite", {
        "name": name, "tests": str(len(rows)), "failures": str(failures), "errors": str(errors),
        "skipped": str(sum(row["status"] == "skipped" for row in rows)),
        "time": f"{sum(row['duration_ms'] for row in rows) / 1000:.3f}",
    })
    for row in rows:
        case = ElementTree.SubElement(suite, "testcase", {
            "name": row["title"], "classname": f"bugpilot.{row['kind']}",
            "time": f"{row['duration_ms'] / 1000:.3f}",
        })
        tag = {"failed": "failure", "blocked": "error", "inconclusive": "error",
               "skipped": "skipped"}.get(row["status"])
        if tag:
            reason = str(row.get("reason") or row["status"])
            printable = "".join(c for c in reason if c in "\t\n" or c.isprintable())
            element = ElementTree.SubElement(case, tag, {"message": printable[:500]})
            if tag != "skipped":
                element.set("type", row["status"])
                element.text = printable
    root = ElementTree.Element("testsuites")
    root.append(suite)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ElementTree.tostring(root, "unicode")


def markdown(name: str, report: dict, rows: list[dict], findings: list[dict]) -> str:
    def cell(value) -> str:
        return str(value or "").replace("|", "\\|").replace("\n", " ")

    counts = report.get("tests") or {}
    lines = [f"# {name}", "", f"Status: **{report.get('status', 'unknown')}**", ""]
    if rows:
        lines += [", ".join(f"{counts.get(key, 0)} {key}" for key in
                            ("passed", "failed", "blocked", "inconclusive", "skipped")), "",
                  "| Test | Result | Reason |", "| --- | --- | --- |",
                  *(f"| {cell(r['title'])} | {r['status']} | {cell(r.get('reason'))[:300]} |"
                    for r in rows), ""]
    if findings:
        lines += ["## Findings", "", "| Severity | Status | Finding |", "| --- | --- | --- |",
                  *(f"| {f['severity']} | {f['status']} | {cell(f['title'])} |" for f in findings)]
    return "\n".join(lines).rstrip() + "\n"


def _value(text: str) -> str:
    return f"fill({text!r})" if PLACEHOLDER.search(text) else repr(text)


def _locator(target: Target) -> str:
    if target.test_id:
        found = f"page.get_by_test_id({target.test_id!r})"
    elif target.role:
        named = f", name={target.name!r}, exact=True" if target.name else ""
        found = f"page.get_by_role({target.role!r}{named})"
    elif target.label:
        found = f"page.get_by_label({target.label!r}, exact=True)"
    elif target.placeholder:
        found = f"page.get_by_placeholder({target.placeholder!r}, exact=True)"
    elif target.text:
        found = f"page.get_by_text({target.text!r}, exact=True)"
    else:
        found = f"page.locator({target.css!r})"
    return f"{found}.nth({target.nth})"


def _browser_line(step: BrowserStep) -> str:
    where, value = _locator(step.target), _value(step.value)
    return {
        "open": f"page.goto(BASE_URL + {value})", "click": f"{where}.click()",
        "fill": f"{where}.fill({value})", "select": f"{where}.select_option({value})",
        "check": f"{where}.check()", "uncheck": f"{where}.uncheck()",
        "press": f"{where}.press({_value(step.value or 'Enter')})", "wait": f"{where}.wait_for()",
        "expect_visible": f"expect({where}).to_be_visible()",
        "expect_hidden": f"expect({where}).to_be_hidden()",
        "expect_text": f"expect({where}).to_contain_text({value})",
        "expect_value": f"expect({where}).to_have_value({value})",
        "expect_url": f"page.wait_for_url(lambda url: {value} in url)",
        "expect_title": f"expect(page).to_have_title(re.compile(re.escape({value})))",
        "expect_count": f"expect({_locator(step.target).rsplit('.nth', 1)[0]})"
                        f".to_have_count(int({value}))",
        "expect_no_errors": "assert not errors, errors",
        "expect_new_text": "page.wait_for_function('([text, count]) => document.body.innerText"
                           ".toLowerCase().split(text).length - 1 > count', arg=["
                           f"{value}.lower(), before.count({value}.lower())])",
        "expect_screenshot": "pass  # Picture comparison only runs in BugPilot",
        "choose": f"{where}.click(); {where}.fill({value}); "
                  f"page.get_by_role('option', name={value}, exact=True).first.click()",
        "upload": f"{where}.set_input_files({{'name': 'made-up.txt', 'mimeType': 'text/plain', "
                  "'buffer': b'Made-up test file'})",
        "forget_session": "page.context.clear_cookies(); "
                          "page.evaluate('localStorage.clear(); sessionStorage.clear()')",
        # Without these, the exported test could pass although it checks something else.
        "code": "raise NotImplementedError('Read the one-time code from your own mailbox here')",
        "open_link": "raise NotImplementedError('Open the link from your own mailbox here')",
        "mock": "raise NotImplementedError('Answer this request with page.route here')",
    }[step.action]


def _api_lines(spec: ApiSpec) -> list[str]:
    lines = ["client = httpx.Client(base_url=BASE_URL, timeout=20)",
             "login = os.environ.get('AUTHORIZATION')"]
    for number, item in enumerate(spec.requests):
        name = f"answer_{number + 1}"
        headers = f"{item.headers!r}"
        if item.authenticated:
            headers = f"{{**{headers}, **({{'Authorization': login}} if login else {{}})}}"
        extra = ""
        if item.body is not None and item.content_type != "none":
            extra = f", {'json' if item.content_type == 'json' else 'data'}={item.body!r}"
        lines += ["", f"# {item.name or item.method + ' ' + item.path}".replace("\n", " "),
                  f"{name} = client.request({item.method!r}, {_value(item.path)}, "
                  f"params={item.query!r}, headers={headers}{extra})"]
        for check in item.assertions:
            if check.type == "status":
                lines.append(f"assert any(part.strip() == str({name}.status_code) or "
                             f"(part.strip().lower().endswith('xx') and part.strip()[0] == "
                             f"str({name}.status_code)[0]) for part in {str(check.value)!r}"
                             f".split(',')), {name}.status_code")
            elif check.type == "schema":
                lines.append(f"Draft202012Validator({check.value!r}).validate({name}.json())")
            elif check.type == "time":
                lines.append(f"assert {name}.elapsed.total_seconds() * 1000 < {check.value!r}")
            elif check.type == "body" and check.op == "contains":
                lines.append(f"assert {check.value!r} in {name}.text")
            else:
                lines.append(f"# Not exported: {check.type} {check.path} {check.op}".replace(
                    "\n", " "))
    return lines


def python_code(title: str, spec: AnySpec, base_url: str) -> str:
    """A stand-alone pytest file. Values from a test appear only as quoted text."""
    if isinstance(spec, FormSpec):
        return compile_regression(join(base_url, spec.path), spec.form_index, spec.steps,
                                  spec.requirement)
    title = json.dumps(title, ensure_ascii=False)[1:-1].replace('"""', "'''")
    if isinstance(spec, ApiSpec):
        head = PREAMBLE.format(title=title, packages="httpx jsonschema", base=base_url,
                               imports="import httpx\nfrom jsonschema import Draft202012Validator")
        source = head + "\n".join(f"    {line}" if line else "" for line in _api_lines(spec)) + "\n"
    elif isinstance(spec, BrowserSpec):
        width, height = SIZES[spec.viewport]
        compares = any(step.action == "expect_new_text" for step in spec.steps)
        head = PREAMBLE.format(
            title=title, packages="playwright", base=base_url,
            imports="from playwright.sync_api import expect, sync_playwright")
        lines = [
            "with sync_playwright() as p:", "    browser = p.chromium.launch()",
            f"    page = browser.new_page(viewport={{'width': {width}, 'height': {height}}})",
            "    errors = []", "    page.on('pageerror', lambda error: errors.append(str(error)))",
            f"    page.goto(BASE_URL + {_value(spec.start)})",
            "    before = ''",
            *(f"    {line}" for step in spec.steps for line in (
                # A later check asks for text that this action made appear.
                ["before = page.locator('body').inner_text().lower()"]
                if compares and not step.asserts else []) + [_browser_line(step)]),
            "    browser.close()",
        ]
        source = head + "\n".join(f"    {line}" for line in lines) + "\n"
    else:
        raise ValueError("Page checks use BugPilot's own measurements, so they have no code version")
    ast.parse(source)
    return source
