"""A prompt for tests that failed or gave no answer, for a person or a coding agent.

Findings have prompts of their own. A test can also fail because the test is wrong or because the
application says nothing, so this prompt asks for that decision first. It repeats what BugPilot
recorded, and calls unknown what is not known."""
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.database import (
    Case,
    Environment,
    Execution,
    FindingRecord,
    Project,
    Run,
    WorkflowCase,
    WorkflowRecord,
)
from bugpilot_core.fix_prompt import CONFIRMED, MAX_TEXT, UNKNOWN, _bullets, _section
from bugpilot_core.security import hide_secrets

# The most useful first.
FAILING = ["failed", "observation", "inconclusive", "blocked"]
MAX_TESTS = 20
MEANING = {
    "failed": "failed: the application did something else than expected",
    "observation": "seen once, not proven: somebody has to decide whether this is wanted",
    "inconclusive": "no clear answer: the application did not show whether it worked",
    "blocked": "could not be carried out",
}


def _short(value: object, limit: int = 400) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else f"{text[:limit]} …"


def _task(status: str, confirmed: bool) -> str:
    if status == "failed" and confirmed:
        return ("Fix the application. BugPilot saw this again in a clean browser, so it is not a "
                "coincidence.")
    if status in {"failed", "observation"}:
        return ("First decide what is wrong: the application or the test. Fix the application if it is. "
                "If the behavior was changed on purpose, say what the test should expect now.")
    return ("Find out why there was no answer. If the application gives the person no message, add one "
            "that says what happened. If the test cannot work like this, say how it has to change.")


def _entered(session: Session, run: Run, row: WorkflowCase, flow: WorkflowRecord) -> list[str]:
    data = row.data
    found = session.execute(select(FindingRecord.id, FindingRecord.title, FindingRecord.status).where(
        FindingRecord.project_id == run.project_id,
        FindingRecord.fingerprint.in_(data.get("findings") or []))).all()
    steps = [step[0].upper() + step[1:] for step in [*str(data.get("preconditions") or "").split("; "),
                               *(f"Enter “{value}” into “{label}”"
                                 for label, value in (data.get("values") or {}).items()),
                               str(data.get("action") or "")] if step]
    return [
        _section("Test", _bullets([
            row.title, f"Result: {MEANING.get(row.status, row.status)}", f"Workflow: {flow.name}",
            f"Page: {data.get('page_url') or flow.page_url}"])),
        _section("Steps", [f"{number}. {step}" for number, step in enumerate(steps, 1)] or "not recorded"),
        _section("Expected", _bullets([
            row.expected or UNKNOWN, f"Where that comes from: {data.get('oracle') or UNKNOWN}"])),
        _section("What happened", _bullets([
            row.actual or UNKNOWN,
            *(f"Finding: {title} ({id}), {status}" for id, title, status in found),
            *(f"Screenshot: {name}" for name in data.get("evidence") or [])])),
        _section("What to do", _task(row.status, any(status in CONFIRMED for *_, status in found))),
    ]


def _saved(session: Session, case: Case, result: Execution) -> list[str]:
    detail = result.detail or {}
    steps, observed = [], []
    for number, step in enumerate(detail.get("steps") or [], 1):
        steps.append(f"{number}. {_short(step.get('name') or '')} ({step.get('status') or UNKNOWN})")
        if step.get("status") in {"passed", "skipped"}:
            continue
        observed += [f"Step {number}: {_short(step['message'])}"] if step.get("message") else []
        observed += [f"Step {number}: {check.get('name')} {_short(check.get('expected'))}, "
                     f"got {_short(check.get('actual'))}"
                     for check in step.get("checks") or [] if not check.get("passed")]
        if step.get("request"):
            answer = (step.get("response") or {}).get("status", "no answer")
            observed.append(f"Step {number}: {step['request'].get('method')} "
                            f"{step['request'].get('url')} ({answer})")
    observed += [f"The page reported: {_short(text)}" for text in
                 [*(detail.get("console_errors") or []), *(detail.get("http_errors") or [])][:6]]
    finding = session.get(FindingRecord, case.finding_id) if case.finding_id else None
    return [
        _section("Test", _bullets([
            f"{case.title} ({case.id}, version {result.case_version})", case.description,
            f"Result: {MEANING.get(result.status, result.status)}"
            + (". It does not fail every time" if result.flaky else ""),
            *([f"Protects against: {finding.title} ({finding.id})"] if finding else []),
            *(f"Requirement: {item}" for item in case.requirements[:5])])),
        _section("Steps", steps or "not recorded"),
        _section("What happened", _bullets([
            _short(detail.get("reason") or ""), *observed,
            *(f"Recording: {detail[key]}" for key in ("video", "trace", "log") if detail.get(key)),
        ]) or UNKNOWN),
        _section("What to do", _task(result.status, False)),
    ]


def build(
    session: Session, run: Run, wanted: list[str], workflow: str = "",
) -> tuple[str, int, int]:
    """The text, how many tests it covers, and how many failing ones did not fit.

    `wanted` holds keys of rows or ids of saved tests. Without it, it is about every failing test of
    the run, or of one workflow."""
    project = session.get_one(Project, run.project_id)
    environment = session.get(Environment, run.request.get("environment_id") or "")
    parts: list[tuple[str, list[str]]] = []
    rows = select(WorkflowCase, WorkflowRecord).join(
        WorkflowRecord, WorkflowCase.workflow_id == WorkflowRecord.id).where(
        WorkflowCase.run_id == run.id, WorkflowCase.status.in_(FAILING)).order_by(
        WorkflowRecord.position, WorkflowCase.position)
    results = select(Case, Execution).join(Execution, Execution.case_id == Case.id).where(
        Execution.run_id == run.id, Execution.status.in_(FAILING)).order_by(Case.title)
    if wanted:
        rows = rows.where(WorkflowCase.key.in_(wanted))
        results = results.where(Execution.case_id.in_(wanted))
    if workflow:
        rows = rows.where(WorkflowRecord.key == workflow)
    parts += [(row.status, _entered(session, run, row, flow)) for row, flow in session.execute(rows)]
    if not workflow:
        parts += [(result.status, _saved(session, case, result))
                  for case, result in session.execute(results)]
    parts.sort(key=lambda part: FAILING.index(part[0]))
    kept = parts[:MAX_TESTS]
    what = "this test" if len(kept) == 1 else f"these {len(kept)} tests"
    text = [
        f"Act as a senior engineer. BugPilot tested a web application, and {what} did not pass.",
        _section("Project", _bullets([
            f"{project.name}, {project.url}",
            f"Application version: {run.request.get('revision') or UNKNOWN}",
            f"Environment: {environment.name if environment else 'the project address'}",
            f"Run: {run.id}"])),
    ]
    if len(kept) > 1:
        text.append("Some of them may have the same cause. Look for it before you treat them one by one.")
    for number, (_, part) in enumerate(kept, 1):
        if len(kept) > 1:
            text.append(f"=== Test {number} of {len(kept)} ===")
        text += part
    text.append(_section("Rules", _bullets([
        "Read the source and follow the steps before you change anything. Quote the files and lines "
        "that prove the cause.",
        "Make the smallest safe change. Do not change, skip or weaken a test only to make it pass.",
        "Add a regression test that fails before the change and passes after it.",
        "Report what you changed and what you ran. BugPilot repeats the steps to confirm it."])))
    return hide_secrets("\n\n".join(text))[:MAX_TEXT], len(kept), len(parts) - len(kept)
