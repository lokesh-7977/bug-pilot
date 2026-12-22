"""A prompt with which a person or a coding agent can fix findings.

It repeats what BugPilot recorded and nothing else. What is not known is called unknown, and a guess
about the cause is called a guess. Each prompt that was generated or edited is kept as a version."""
from typing import Literal
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bugpilot_core.app_map import template
from bugpilot_core.database import (
    Case,
    Environment,
    FindingRecord,
    FixPrompt,
    FixPromptFinding,
    Project,
    Run,
    SourceSnapshot,
    WorkflowCase,
    WorkflowRecord,
)
from bugpilot_core.reliability import digest
from bugpilot_core.security import hide_secrets

Mode = Literal["concise", "detailed", "investigation"]
MAX_FINDINGS = 10
MAX_TEXT = 60_000
# BugPilot saw these more than once. Everything else has to be confirmed before it is changed.
CONFIRMED = {"verified", "intermittent", "reopened"}
STATUS = {
    "verified": "verified, reproduced in a clean browser", "reopened": "seen again after a fix",
    "intermittent": "intermittent, it comes back only some of the time",
    "suspected": "suspected, not proven", "inconclusive": "inconclusive",
    "not_reproduced": "seen once, and not again when the steps were repeated",
    "false_positive": "a person decided that this is not a bug",
    "ignored": "a person decided to leave this as it is", "resolved": "resolved",
}
BASIS = {
    "deterministic": "a rule that the page, the browser or a standard states",
    "heuristic": "common practice. No approved requirement says so, so confirm that it is wanted",
    "ai": "the reading of a language model. Confirm it before you change anything",
}
# Where such a defect usually comes from, by the rule that found it.
CAUSES = {
    "semantic_date_order": "Neither the form nor the server compares the two dates before saving.",
    "semantic_password_confirmation_pair": "The repeated password is not compared with the first one.",
    "honest_error_state": "The success message is shown without waiting for the answer of the server, "
                          "or a failed request is caught and ignored.",
    "saved_record_is_kept": "The record is not stored, is stored with another value, or the list "
                            "leaves it out.",
    "http_status_contract": "The server does not handle this input and an exception reaches the client.",
    "browser_runtime_contract": "The code of the page uses a value that is missing in this state.",
    "robust_text_handling": "The text is not escaped or encoded on its way to storage or to the page.",
}
SEARCH_CAUSES = {
    "case": "The search compares upper and lower case.",
    "spaces": "The search text is not trimmed.",
    "race": "The answer to an older search arrives late and replaces the newer one.",
    "clear": "Clearing the search box does not load the complete list again.",
    "apostrophe": "The search text is not escaped or encoded before it is used.",
    "nonsense": "An empty result is not handled.",
    "pages": "The pages of the list overlap, for example because the order is not fixed.",
    "sort": "The column is compared as text, or only the records of the current page are sorted.",
    "filter": "The chosen value is not sent with the request, or is ignored.",
}
INSTRUCTIONS = {
    "detailed": [
        "Inspect the source, confirm the cause, implement the smallest safe fix and run the "
        "relevant tests.",
        "Preserve unrelated behavior. Do not weaken, skip or delete assertions.",
        "Report the changed files and the results.",
        "Return the finding for independent verification. It stays open until BugPilot repeats the "
        "steps and they pass.",
    ],
    "investigation": [
        "Investigate only. Do not change application code yet.",
        "Reproduce the steps, read the source, and decide whether this is a defect.",
        "Report what you found, with the files and lines that prove it. If it is a defect, propose "
        "the smallest safe fix and a regression test. If it is not, say why.",
        "Where the expected behavior is not written down, ask instead of assuming.",
    ],
}
UNKNOWN = "unknown"


def group_of(finding_ids: list[str]) -> str:
    """Versions are counted for each set of findings, whatever their order."""
    return digest(sorted(set(finding_ids)))


def effective(records: list[FindingRecord], mode: Mode) -> Mode:
    """Nobody should be told to fix what was never confirmed."""
    return mode if all(record.status in CONFIRMED for record in records) else "investigation"


def _section(title: str, lines: list[str] | str) -> str:
    body = [lines] if isinstance(lines, str) else lines
    return "\n".join([f"{title}:", *(line for line in body if line)])


def _bullets(items: list[str]) -> list[str]:
    return [f"- {' '.join(item.split())}" for item in items if item.strip()]


def _evidence(record: FindingRecord) -> list[dict]:
    return [item for item in record.data.get("evidence") or [] if isinstance(item, dict)]


def _row(session: Session, record: FindingRecord) -> tuple[WorkflowCase, WorkflowRecord] | None:
    """The line of the value table that led to this finding."""
    run_id = record.data.get("run_id") or record.last_run_id
    rows = session.execute(select(WorkflowCase, WorkflowRecord).join(
        WorkflowRecord, WorkflowCase.workflow_id == WorkflowRecord.id,
    ).where(WorkflowCase.run_id == run_id).order_by(WorkflowCase.position))
    return next(((row, owner) for row, owner in rows
                 if record.fingerprint in (row.data.get("findings") or [])), None)


def _endpoints(record: FindingRecord) -> list[str]:
    """Requests that were seen, as "POST /api/clients (201)"."""
    seen: list[str] = []
    for item in _evidence(record):
        for write in item.get("writes") or []:
            method, status, path = [*write.split(" ", 2), "", ""][:3]
            seen.append(f"{method} {path} ({status})")
        seen += item.get("http_errors") or []
    return list(dict.fromkeys(seen))


def _sources(snapshot: SourceSnapshot | None, record: FindingRecord) -> list[str]:
    """Files that declare the affected page or endpoint. Never a guess about the faulty line."""
    if snapshot is None:
        return []
    paths = {("page", urlsplit(record.data.get("page_url") or "").path or "/")}
    for endpoint in _endpoints(record):
        path = next((part for part in endpoint.split() if "/" in part), "")
        paths.add(("endpoint", urlsplit(path).path))
    found = []
    for route in snapshot.analysis.get("routes") or []:
        if route.get("file") and any(
                kind == route["kind"] and path and template(route["path"]).fullmatch(path)
                for kind, path in paths):
            name = f"{route['method']} {route['path']}".strip()
            found.append(f"{route['file']}:{route.get('line', 1)} declares {name}")
    return list(dict.fromkeys(found))[:8]


def _cause(record: FindingRecord) -> str:
    data = record.data
    rule = str(next(iter(_evidence(record)), {}).get("rule", "")).split("_")[0]
    guess = SEARCH_CAUSES.get(rule) if data.get("category") == "search" else None
    guess = guess or CAUSES.get(data.get("expectation_source", ""))
    if guess is None and data.get("category") == "form_validation":
        guess = "The limit of the field is not checked before saving, in the form, on the server or both."
    return (f"Hypothesis, not confirmed: {guess}" if guess
            else "Unknown. Only the behavior from outside was observed.")


def _observed(record: FindingRecord) -> list[str]:
    facts = []
    for item in _evidence(record):
        if item.get("detail"):
            facts.append(str(item["detail"]))
        for key, name in (
            ("page_errors", "JavaScript error"), ("http_errors", "Server answer"),
            ("alert_messages", "Error message"), ("status_messages", "Status message"),
            ("messages", "Short message"), ("validation_errors", "Validation message"),
            ("console_errors", "Console error"), ("network_failures", "Failed request"),
        ):
            facts += [f"{name}: {text}" for text in (item.get(key) or [])[:3]]
        facts += [f"Message at {label}: {text}"
                  for label, text in list((item.get("field_errors") or {}).items())[:3]]
        if item.get("help_url"):
            facts.append(f"Explanation of the rule: {item['help_url']}")
    return list(dict.fromkeys(facts))[:15]


def _finding(
    session: Session, project: Project, record: FindingRecord, snapshot: SourceSnapshot | None,
    mode: Mode,
) -> list[str]:
    data, checks = record.data, record.data.get("verification") or {}
    run = session.get(Run, data.get("run_id") or record.last_run_id)
    request = (run.request if run else None) or {}
    environment = session.get(Environment, request.get("environment_id") or "")
    row = _row(session, record)
    case = session.scalar(select(Case).where(Case.finding_id == record.id).limit(1))
    attempts, again = int(checks.get("attempts") or 0), int(checks.get("reproductions") or 0)
    shots = [item["screenshot"] for item in _evidence(record) if item.get("screenshot")]
    sources, steps = _sources(snapshot, record), data.get("reproduction_steps") or []
    version = request.get("revision") or UNKNOWN
    endpoints = _endpoints(record)
    values = []
    if row:
        values = [f"{name}: {value}" for name, value in (row[0].data.get("values") or {}).items()]
        values = values or ([f"{row[0].field}: {row[0].value}"] if row[0].value else [])
    signed_in = bool(request.get("credential_reference"))
    parts = [
        _section("Project / application version / environment", _bullets([
            f"Project: {project.name}, {project.url}", f"Application version: {version}",
            f"Environment: {environment.name if environment else 'the project address'}"])),
        _section("Finding ID / title / severity / verification status", _bullets([
            f"ID: {record.id}", f"Title: {record.title}", f"Severity: {record.severity}",
            f"Status: {STATUS.get(record.status, record.status)}"])),
        _section("Affected workflow / URL / role / endpoint", _bullets([
            f"Workflow: {row[1].name if row else UNKNOWN}",
            *(f"URL: {page}" for page in
              (data.get("affected_pages") or [data.get("page_url") or UNKNOWN])[:8]),
            f"Role: {'the signed-in person whose session was used' if signed_in else 'not signed in'}",
            *(f"Endpoint: {item}" for item in endpoints[:5] or [UNKNOWN])])),
        _section("Expected behavior and approved oracle", _bullets([
            str(data.get("expected") or UNKNOWN), f"Rule: {data.get('source') or UNKNOWN}",
            f"Basis: {BASIS.get(record.basis, record.basis)}"])),
        _section("Actual behavior and failed assertions", _bullets([
            str(data.get("actual") or UNKNOWN),
            *([f"Failed assertion: {row[0].expected}. Observed: {row[0].actual}"] if row else [])])),
        _section("Numbered reproduction steps",
                 [f"{number}. {step}" for number, step in enumerate(steps, 1)] or "not recorded"),
    ]
    if mode != "concise":
        conditions = str(row[0].data.get("preconditions") or "") if row else ""
        parts.insert(5, _section("Preconditions and sanitized test values", _bullets(
            [conditions, *values]) or "none recorded"))
        parts += [
            _section("Independent verification attempts and evidence references", _bullets([
                f"{again} of {attempts} repeat checks in a clean browser showed it again"
                if attempts else "not repeated yet",
                f"Run: {data.get('run_id') or record.last_run_id}",
                *(f"Screenshot: {name}" for name in dict.fromkeys(shots)),
                *([f"Video: {data['video_file']}"] if data.get("video_file") else []),
                *([f"Trace: {data['trace_file']}"] if data.get("trace_file") else [])])),
            _section("Confirmed facts", _bullets(_observed(record)) or
                     "none beyond the behavior described above"),
        ]
    parts += [
        _section("Verified source paths, symbols and lines", _bullets([
            *sources, "These files declare the page or endpoint. They were not shown to contain "
                      "the cause."]) if sources else f"{UNKNOWN}. Find them in the source"),
        _section("Suspected root cause", _cause(record)),
        _section("Suggested investigation and smallest safe fix", _bullets([
            "Follow the steps, then find the code that handles this page"
            + (" and these requests" if endpoints else ""),
            "Check the rule in the browser and on the server, because the page alone can be bypassed"
            if data.get("category") == "form_validation" else
            "Change the cause, not the message or the test"])),
        _section("Regression test and acceptance criteria", _bullets([
            f"BugPilot test: {case.title} ({case.id})" if case else
            "Add a test that fails before the fix and passes after it",
            f"Accepted when: {data.get('expected') or UNKNOWN}",
            "The steps above no longer lead to the actual behavior"])),
    ]
    return parts


def build(
    session: Session, project: Project, records: list[FindingRecord], mode: Mode,
) -> tuple[Mode, str]:
    """The prompt and the mode it really has. Uncertain findings can only be investigated."""
    mode = effective(records, mode)
    snapshot = session.scalar(select(SourceSnapshot).where(
        SourceSnapshot.project_id == project.id).order_by(SourceSnapshot.created_at.desc()).limit(1))
    what = "this BugPilot finding" if len(records) == 1 else f"these {len(records)} BugPilot findings"
    verb = "Investigate" if mode == "investigation" else "Investigate and fix"
    parts = [f"Act as a senior engineer. {verb} {what}."]
    if len(records) > 1:
        parts.append("They may share a cause. Look for it before you treat them one by one.")
    for number, record in enumerate(records, 1):
        if len(records) > 1:
            parts.append(f"=== Finding {number} of {len(records)} ===")
        parts += _finding(session, project, record, snapshot, mode)
    rules = INSTRUCTIONS["investigation" if mode == "investigation" else "detailed"]
    parts.append(_section("Instructions", _bullets(rules)))
    return mode, hide_secrets("\n\n".join(parts))[:MAX_TEXT]


def versions(session: Session, finding_ids: list[str]) -> list[FixPrompt]:
    return list(session.scalars(select(FixPrompt).where(
        FixPrompt.group_key == group_of(finding_ids)).order_by(FixPrompt.version.desc()).limit(50)))


def keep(
    session: Session, project: Project, records: list[FindingRecord], mode: Mode, text: str,
    origin: Literal["generated", "edited"], actor: str,
) -> FixPrompt:
    """Store a version. The same text twice in a row stays one version."""
    group, text = group_of([record.id for record in records]), hide_secrets(text)[:MAX_TEXT]
    # Locked, so that two people cannot take the same number.
    session.get(Project, project.id, with_for_update=True)
    latest = session.scalar(select(FixPrompt).where(FixPrompt.group_key == group).order_by(
        FixPrompt.version.desc()).limit(1))
    if latest and latest.text == text and latest.mode == mode:
        return latest
    number = session.scalar(select(func.max(FixPrompt.version)).where(
        FixPrompt.group_key == group)) or 0
    row = FixPrompt(project_id=project.id, group_key=group, version=number + 1, mode=mode,
                    origin=origin, text=text, actor=actor)
    session.add(row)
    session.flush()
    session.add_all(FixPromptFinding(prompt_id=row.id, finding_id=record.id) for record in records)
    return row
