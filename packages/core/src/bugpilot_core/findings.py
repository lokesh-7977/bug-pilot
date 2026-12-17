"""Candidate detection, severity and deduplication. No model judgment is involved."""
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from bugpilot_core.contracts import Dataset, FormInfo, Outcome
from bugpilot_core.reliability import digest, normalize_text

Severity = Literal["critical", "high", "medium", "low", "informational"]
Status = Literal["verified", "intermittent", "unverified", "needs_review"]
SEMANTIC_SOURCES = {"semantic_password_confirmation_pair", "semantic_date_order"}
SENSITIVE_FIELDS = {"password", "password_confirmation", "email"}


def fingerprint(dataset: Dataset) -> str:
    return digest([dataset.page_url, dataset.form_index, dataset.invalid_field, dataset.source])


def form_steps(form: FormInfo, dataset: Dataset) -> list[str]:
    """Steps a person can follow by hand, with the exact synthetic values."""
    steps = [f"Open “{control.name}”" for control in form.reveal]
    for item in form.fields:
        value = dataset.values.get(str(item.index))
        if value is None:
            continue
        shown = value if len(value) <= 60 else f"{value[:40]}… ({len(value)} characters)"
        steps.append(f"{item.label}: enter “{shown}”" if value else f"{item.label}: leave it empty")
    return [*steps, f"Choose “{form.submit_label}”" if form.submit_label else "Send the form"]


def classify_reproduction(
    attempts: int, reproductions: int, grounded: bool
) -> tuple[Status, Literal["low", "medium", "high"], str]:
    """Return status, confidence and reproduction class from measured replays only."""
    if not attempts:
        return "unverified", "low", "not_attempted"
    if not reproductions:
        return "unverified", "low", "not_reproduced"
    if reproductions < attempts:
        return "intermittent", "medium", "intermittently_reproducible"
    if not grounded:
        return "needs_review", "low", "requires_human_review"
    return "verified", "high", "consistently_reproducible"


@dataclass
class Candidate:
    """A defect hypothesis plus the deterministic check that can reproduce it."""
    id: str
    title: str
    expected: str
    actual: str
    category: str
    severity: Severity
    source: str
    expectation_source: str
    reproduced: Callable[[Outcome], bool]
    grounded: bool = True
    # Only validation defects have an acceptance oracle the test compiler understands.
    regression: bool = False
    last_step: str = ""
    extra: dict = field(default_factory=dict)


def _validation_severity(dataset: Dataset) -> Severity:
    if dataset.expectation_source in SEMANTIC_SOURCES:
        return "low"
    semantic = dataset.field_mappings.get(str(dataset.invalid_field), "")
    return "medium" if dataset.category == "negative" or semantic in SENSITIVE_FIELDS else "low"


def scenario_candidates(dataset: Dataset, outcome: Outcome) -> list[Candidate]:
    """Derive candidates from one executed scenario."""
    found: list[Candidate] = []
    if dataset.expected == "reject" and outcome.accepted:
        grounded = dataset.expectation_source not in SEMANTIC_SOURCES
        found.append(Candidate(
            id=fingerprint(dataset), title=f"Wrong input accepted. {dataset.title}",
            expected="The form refuses this value and says why",
            actual="The page reported success",
            category="form_validation", severity=_validation_severity(dataset),
            source=dataset.source, expectation_source=dataset.expectation_source,
            reproduced=lambda replay: replay.accepted, grounded=grounded, regression=grounded,
            last_step="The page reports success although the value is wrong",
        ))
    if dataset.fault and outcome.accepted:
        found.append(Candidate(
            id=digest(["false_success", dataset.page_url, dataset.form_index]),
            title="The form reports success although nothing could be saved",
            expected="The page says that saving failed, and keeps what was typed",
            actual="The page reported success after its saving request could not reach the server",
            category="functional", severity="high", source=dataset.source,
            expectation_source=dataset.expectation_source,
            reproduced=lambda replay: replay.accepted,
            last_step="Cut the connection before sending the form. The page still reports success",
        ))
    if outcome.accepted and outcome.persisted is False:
        found.append(Candidate(
            id=digest(["not_kept", dataset.page_url, dataset.form_index]),
            title="The form reports success, but the new record cannot be found",
            expected="A saved record is in the list after the page is opened again",
            actual="The page was opened again, and its own search did not find the new record",
            category="data", severity="high",
            source="The message of the page, compared with its list after a reload",
            expectation_source="saved_record_is_kept",
            reproduced=lambda replay: replay.accepted and replay.persisted is False,
            # The list may leave some records out on purpose, or show them later.
            grounded=False, last_step="Open the page again and search for the new record",
        ))
    for message in outcome.page_errors:
        signature = normalize_text(message)
        found.append(Candidate(
            id=digest(["page_error", dataset.page_url, signature]),
            title=f"Unhandled JavaScript exception: {signature[:120]}",
            expected="The interaction completes without an unhandled JavaScript exception",
            actual=message, category="runtime", severity="medium",
            source="Browser pageerror event", expectation_source="browser_runtime_contract",
            reproduced=lambda replay, signature=signature: signature in {
                normalize_text(item) for item in replay.page_errors
            },
            last_step="Observe the unhandled exception reported by the browser",
        ))
    for message in outcome.http_errors:
        match = re.match(r"HTTP (5\d\d) (\w+) (\S+)", message)
        if not match:
            continue
        signature = normalize_text(message)
        found.append(Candidate(
            id=digest(["server_error", signature]),
            title=f"Server error {match[1]} from {match[2]} {match[3]}"[:200],
            expected="Synthetic input is handled without a server error",
            actual=message, category="network", severity="high",
            source="Observed same-origin HTTP response", expectation_source="http_status_contract",
            reproduced=lambda replay, signature=signature: signature in {
                normalize_text(item) for item in replay.http_errors
            },
            last_step="Observe the server error response",
        ))
    return found
