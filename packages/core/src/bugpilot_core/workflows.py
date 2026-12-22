"""Workflows: one form, one search or one set of page checks, tested to the end before the next.

A run has a queue of workflows and works on exactly one at a time. Every planned test is a row in a
value table. A workflow may only be left through `gate`, which makes sure that each row has an
outcome, each suspected defect was looked at again, and what stays behind is written down.

A workflow that began runs all of its tests. When they cannot all be run, `unfinished` is set and
the run does not start another one, unless the person who started it chose otherwise."""
import re
from collections import Counter

from bugpilot_core.contracts import Dataset, FieldInfo, Finding, FormInfo, Outcome
from bugpilot_core.data import ANY_OPTION
from bugpilot_core.security import redact_text

# waiting and running are the only states of a workflow that is not finished.
OPEN = {"waiting", "running"}
CONCLUSIVE = {"passed", "failed"}
EXECUTED = {"passed", "failed", "observation", "inconclusive"}
TERMINAL = EXECUTED | {"blocked", "skipped", "cancelled"}

# The kinds of tests that every workflow has to think about. What a workflow leaves out needs a
# reason, so that a missing test never looks like a passed one.
CATEGORIES = {
    "positive": "Correct use", "missing": "Missing input", "negative": "Wrong input",
    "boundary": "Limits", "duplicates": "Duplicates", "relationship": "Fields that belong together",
    "security": "Unusual text", "error": "Faults and their handling", "recovery": "Recovery",
    "race": "Order of answers", "permission": "Rights", "exploratory": "Exploration",
}
# Saved tests and journeys consist of what a person or a model wrote, not of planned kinds.
SAVED = {"tests": ("saved", "Saved tests"), "journey": ("step", "Steps of the journey")}
FORM_OMITTED = {
    "missing": "No field is marked as required",
    "negative": "No field has a format that could be wrong",
    "boundary": "No field has a limit",
    "duplicates": "No approved requirement says which value has to be unique",
    "relationship": "No fields were recognized that depend on each other",
    "security": "No field takes free text",
    "race": "A form is sent once, so answers cannot change places",
    "permission": "Needs a second login with fewer rights",
    "recovery": "The form never refused the correct values, so nothing had to be corrected",
    "exploratory": "Only planned tests were run",
}
SEARCH_OMITTED = {"relationship": "A search box is a single field"}
QUALITY_OMITTED = {
    category: "Page checks only look at the page" for category in CATEGORIES if category != "positive"}
CHECK_NAMES = {
    "runtime": ("Loading", "The page loads without errors"),
    "links": ("Links", "Links on this site lead to a page"),
    "accessibility": ("Accessibility", "The automated WCAG A and AA rules are met"),
    "responsive": ("Width", "The content fits the width of the screen"),
    "controls": ("Controls", "Controls that promise to open something do so"),
    "performance": ("Speed", "The page is faster than the limits for a poor page"),
    "inputs": ("Fields and buttons", "Using them causes no error"),
}
CREATING = re.compile(r"^\W*(save|create|add|new|submit|register)\b\W*", re.I)


def workflow(number: int, kind: str, name: str, page_url: str, objective: str, **more) -> dict:
    return {
        "id": f"w{number}", "position": number, "kind": kind, "name": name[:200],
        "page_url": page_url, "objective": objective, "status": "waiting", "reason": "",
        "depends_on": [], "ref": None, "coverage": [], "counts": {}, "findings": [],
        "cleanup": "", "limits": [], "duration_ms": 0, "cost_usd": 0.0, **more}


def noun(text: str) -> str:
    """vendor, for "Add new vendor" and for a field called "Vendors *"."""
    plain = CREATING.sub("", CREATING.sub("", re.sub(r"[^\w\s]", " ", text).strip())).casefold()
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[:-1] if plain.endswith("s") and not plain.endswith("ss") else plain


def name_of(form: FormInfo) -> str:
    """The words on the button that opens the form say more than its own button, such as Save."""
    opener = form.reveal[-1].name if form.reveal else ""
    return opener if opener and not noun(form.submit_label) else form.submit_label or "Form"


def form_workflow(number: int, form: FormInfo, reason: str = "") -> dict:
    name = name_of(form)
    item = workflow(
        number, "form", name, form.page_url or "",
        f"Fill in and send “{name}” with correct, wrong and unusual values", ref=form.index,
        status="skipped" if reason else "waiting", reason=reason,
        cleanup="Nothing was sent" if reason else "")
    if reason:
        item["coverage"] = [{**row, "reason": reason} for row in coverage(item, [])]
    return item


def search_workflow(number: int, index: int, item: dict) -> dict:
    label = item["field"]["label"]
    return workflow(number, "search", label, item["page_url"],
                    f"Search with “{label}” and compare the list with what it should show", ref=index)


def link(workflows: list[dict], forms: list[FormInfo]) -> None:
    """A form that needs a vendor waits for the form that creates one, when both are waiting."""
    by_index = {form.index: form for form in forms}
    creates = {noun(item["name"]): item["id"] for item in workflows
               if item["kind"] == "form" and item["status"] == "waiting" and noun(item["name"])}
    needs = {item["id"]: item["depends_on"] for item in workflows}
    for item in workflows:
        form = by_index.get(item["ref"]) if item["kind"] == "form" else None
        if item["status"] != "waiting" or form is None:
            continue
        for field in form.fields:
            first = creates.get(noun(field.label)) if field.kind in {"combobox", "select"} else None
            if (first and field.required and first != item["id"] and first not in item["depends_on"]
                    and item["id"] not in needs.get(first, [])):
                item["depends_on"].append(first)


def stuck(workflows: list[dict]) -> dict | None:
    """A workflow that began and could not be finished."""
    return next((item for item in workflows if item.get("unfinished")), None)


def following(workflows: list[dict]) -> dict | None:
    """The first waiting workflow whose prerequisites are finished."""
    waiting = [item for item in workflows if item["status"] == "waiting"]
    open_ids = {item["id"] for item in workflows if item["status"] in OPEN}
    return next((item for item in waiting if not open_ids & set(item["depends_on"])),
                waiting[0] if waiting else None)


def _shown(value: str, kind: str) -> str:
    if kind == "password":
        return "(hidden)" if value else "(empty)"
    if value == ANY_OPTION:
        return "(first option)"
    if len(value) > 80:
        return f"{value[:40]}… ({len(value)} characters)"
    return value if value else "(empty)"


def _plain(label: str) -> str:
    """Without the star that marks a required field."""
    return re.sub(r"\s*\*+\s*$", "", label) or label


def _field(form: FormInfo, index: int | None) -> FieldInfo | None:
    return next((field for field in form.fields if field.index == index), None)


def row(owner: dict, id: str, title: str, category: str, **more) -> dict:
    return {
        "id": f"{owner['id']}:{id}", "workflow": owner["id"], "workflow_name": owner["name"],
        "page_url": owner["page_url"], "title": title, "field": "", "action": "", "value": "",
        "values": {}, "category": category, "seed": None, "preconditions": "", "expected": "",
        "oracle": "", "actual": "", "status": "planned", "duration_ms": 0, "evidence": [],
        "findings": [], "cleanup": "", **more}


def form_row(owner: dict, dataset: Dataset, form: FormInfo) -> dict:
    field = _field(form, dataset.invalid_field)
    values = {_plain(item.label): _shown(dataset.values.get(str(item.index), ""), item.kind)
              for item in form.fields}
    boundary = dataset.category == "boundary" and field is None
    category = ("missing" if dataset.id.endswith("-required") else dataset.category)
    return row(
        owner, dataset.id, dataset.title, category, field=_plain(field.label) if field else "",
        action=f"Send “{form.submit_label}”",
        value=_shown(dataset.values.get(str(dataset.invalid_field), ""), field.kind) if field
        else dataset.title if boundary else "; ".join(
            f"{label}: {value}" for label, value in values.items())[:400],
        values=values, seed=dataset.seed,
        preconditions="; ".join([f"Open {owner['page_url']}",
                                 *(f"open “{ref.name}”" for ref in form.reveal)]
                                + (["break the connection before sending"] if dataset.fault else [])),
        expected={"accept": "The form takes these values",
                  "reject": "The form refuses this value and says why",
                  "handle": "The page does not report success" if dataset.fault
                  else "Taken or refused, without an error"}[dataset.expected],
        oracle=dataset.source)


def filled(item: dict, form: FormInfo, dataset: Dataset, result: dict, outcome: Outcome | None) -> dict:
    """The row after its test. `result` is what the run decided about it."""
    status = {"stale": "blocked", "uncertain": "inconclusive"}.get(result["status"], result["status"])
    if outcome is None:
        return {**item, "status": status,
                "cleanup": ("Unknown submission outcome. Inspect the target before retrying."
                            if result["status"] == "uncertain" else item["cleanup"]),
                "actual": {"StaleFormError": "The form changed, so this test no longer fits it"}.get(
                    str(result.get("error")), str(result.get("error") or "Not executed"))}
    kinds = {field.label: field.kind for field in form.fields}
    used = {_plain(label): _shown(value, kinds.get(label, "")) for label, value in outcome.used_values.items()}
    said = outcome.note or "; ".join([*outcome.messages, *outcome.status_messages][:3])
    answer = "Taken" if outcome.accepted else "Refused" if outcome.rejected else "Unclear"
    if outcome.input_prevented:
        answer, said = "The field does not take this value", ""
    if outcome.persisted is not None:
        said += ". The new record is in the list after a reload" if outcome.persisted else (
            ". The new record was not found after a reload")
    if outcome.corrections:
        changed = ", ".join(f"{fix['field']} to {_shown(fix['to'], '')}" for fix in outcome.corrections)
        said += f". Corrected after a message of the form: {changed}"
    field = _field(form, dataset.invalid_field)
    return {
        **item, "status": status, "values": {**item["values"], **used},
        "value": used.get(_plain(field.label), item["value"]) if field else item["value"]
        if dataset.category != "positive" else "; ".join(
            f"{label}: {value}" for label, value in used.items())[:400],
        "actual": redact_text(f"{answer}. {said.lstrip('. ')}".strip(), 600),
        "duration_ms": outcome.duration_ms, "evidence": [outcome.screenshot] if outcome.screenshot else [],
        "cleanup": f"Left in the application: {_mark(outcome)}" if outcome.accepted and not dataset.fault
        else "Nothing to clean up"}


def _mark(outcome: Outcome) -> str:
    named = [value for value in outcome.used_values.values() if value.startswith("QA")]
    return (named or [next(iter(outcome.used_values.values()), "one record")])[0][:80]


def coverage(item: dict, rows: list[dict]) -> list[dict]:
    """Which kinds of tests were planned and run, and why the others were not."""
    if item["kind"] in SAVED:
        category, name = SAVED[item["kind"]]
        return [{"category": category, "name": name, "planned": len(rows),
                 "executed": sum(entry["status"] in EXECUTED for entry in rows),
                 "reason": "" if rows else "There was nothing to run"}]
    reasons = {"form": FORM_OMITTED, "search": SEARCH_OMITTED}.get(item["kind"], QUALITY_OMITTED)
    reasons = {**reasons, **(item.get("omitted") or {})}
    matrix = []
    for category, name in CATEGORIES.items():
        mine = [entry for entry in rows if entry["category"] == category]
        recovered = item["kind"] == "form" and category == "recovery" and any(
            "Corrected after" in entry["actual"] for entry in rows)
        matrix.append({
            "category": category, "name": name, "planned": len(mine) + recovered,
            "executed": sum(entry["status"] in EXECUTED for entry in mine) + recovered,
            "reason": "" if mine or recovered else reasons.get(category, "Not part of this workflow")})
    return matrix


def judge(item: dict, rows: list[dict], findings: list[dict]) -> str:
    """The result of a workflow. It says nothing about whether a defect was fixed."""
    states = Counter(entry["status"] for entry in rows)
    if states["cancelled"]:
        return "cancelled"
    if states["failed"] or any(entry["id"] in item["findings"] for entry in findings):
        return "completed_with_findings"
    if not any(states[status] for status in EXECUTED):
        return "blocked" if states["blocked"] else "skipped"
    if not states["passed"] and states["inconclusive"]:
        return "inconclusive"
    return "partial" if states["skipped"] or states["blocked"] else "completed"


class GateError(RuntimeError):
    """A workflow was about to be left although something is missing."""


def gate(item: dict, rows: list[dict], findings: list[dict]) -> None:
    unfinished = [entry["id"] for entry in rows if entry["status"] not in TERMINAL]
    if unfinished:
        raise GateError(f"Tests without an outcome: {', '.join(unfinished[:5])}")
    known = {entry["id"]: entry for entry in findings}
    for finding_id in item["findings"]:
        finding = known.get(finding_id)
        if finding is None or "attempts" not in finding["verification"]:
            raise GateError(f"The finding {finding_id} was not looked at again")
        if not item.get("regressions", {}).get(finding_id):
            raise GateError("Missing regression status")
        if item.get("fix_prompts", {}).get(finding_id) not in {"not_requested", "generated", "failed"}:
            raise GateError("Missing fix prompt status")
    if not item["cleanup"]:
        raise GateError("Nobody wrote down what stays in the application")
    if not item["coverage"]:
        raise GateError("The coverage was not updated")


def close(item: dict, rows: list[dict], findings: list[dict], duration_ms: int, cost: float,
          reason: str = "", state: str = "skipped") -> tuple[dict, list[dict]]:
    """Finish a workflow. What was not executed says so, and is never counted as passed."""
    rows = [entry if entry["status"] in TERMINAL else
            {**entry, "status": state, "actual": reason or "Not executed"} for entry in rows]
    left = list(dict.fromkeys(entry["cleanup"].removeprefix("Left in the application: ")
                              for entry in rows if entry["cleanup"].startswith("Left")))
    mine = [entry for entry in findings if entry["id"] in item["findings"]]
    done = {
        **item, "reason": reason or item["reason"], "duration_ms": duration_ms,
        "cost_usd": round(cost, 6), "counts": dict(Counter(entry["status"] for entry in rows)),
        "coverage": coverage(item, rows),
        "cleanup": (f"{len(left)} test record{'' if len(left) == 1 else 's'} stay in the application, "
                    f"because BugPilot has no approved way to remove them: {', '.join(left[:10])}"
                    if left else "Nothing was left behind"),
        "regressions": {entry["id"]: entry.get("regression_status") or "not_generated"
                        for entry in mine},
        "fix_prompts": {entry["id"]: entry.get("fix_prompt_status", "not_requested")
                        for entry in mine},
        "limits": limits(item, rows)}
    done["status"] = judge(done, rows, findings)
    if any(entry["cleanup"].startswith("Unknown submission") for entry in rows):
        warning = "Unknown submission outcome. Inspect the target before retrying."
        done["cleanup"] = f"{warning} {done['cleanup']}" if left else warning
        if done["status"] == "completed":
            done["status"] = "partial"
    if state == "cancelled":
        done["status"] = "cancelled"
    return done, rows


def limits(item: dict, rows: list[dict]) -> list[str]:
    said = []
    skipped = sum(entry["status"] in {"skipped", "cancelled"} for entry in rows)
    if skipped:
        said.append(f"{skipped} planned tests were not executed")
    if any(entry["status"] == "blocked" for entry in rows):
        said.append("Some tests could not start")
    if item["kind"] == "form":
        said.append("What the server stored is only checked through the pages of the application")
    if item["kind"] == "search":
        said.append("Only the records on the opened pages of the list were compared")
        if any(entry["status"] == "observation" for entry in rows):
            said.append("Some results are only observations, because no approved requirement "
                        "says what is right")
    return said


def quality_rows(owner: dict, pages: list[str], checks: list[str], summary: dict,
                 findings: list[Finding]) -> list[dict]:
    """One row for each page and check, after the page checks ran."""
    done, shots = set(summary.get("pages_audited", [])), summary.get("screenshots", {})
    rows = []
    for number, page_url in enumerate(dict.fromkeys(pages)):
        for check in checks:
            name, expected = CHECK_NAMES.get(check, (check, ""))
            mine = [item for item in findings if item.category == check
                    and page_url in (item.affected_pages or [item.page_url])]
            real = [item for item in mine if item.status in {"verified", "intermittent"}]
            rows.append(row(
                owner, f"{number}:{check}", name, "positive", page_url=page_url, action="Open the page",
                value=page_url, expected=expected, oracle=mine[0].source if mine else "Page check",
                status="failed" if real else "inconclusive" if mine else
                "passed" if page_url in done else "skipped",
                actual=mine[0].title if mine else "No problem found" if page_url in done
                else summary.get("reason") or "The page was not checked",
                evidence=[shots[page_url]] if page_url in shots else [],
                findings=[item.id for item in mine], cleanup="Nothing to clean up"))
    return rows
