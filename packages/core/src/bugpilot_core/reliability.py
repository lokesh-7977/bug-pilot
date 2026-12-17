"""Deterministic loop prevention, state fingerprints and failure classification."""
import hashlib
import json
import re
from collections import Counter
from typing import Literal

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from pydantic import ValidationError

from bugpilot_core.budget import BudgetExceeded
from bugpilot_core.security import PolicyError, SiteNotFound

FailureClass = Literal[
    "recoverable", "non_recoverable", "requires_human_input", "requires_authorization",
    "budget_exhausted", "application_unavailable", "scenario_blocked",
]
UNAVAILABLE = ("err_connection_refused", "err_connection_reset", "err_name_not_resolved",
               "err_address_unreachable", "err_empty_response", "err_connection_closed",
               "err_network_changed", "err_internet_disconnected",
               "err_socks_connection", "err_cert", "err_ssl")
# Values that change on every render must not make an equivalent state look new.
UNSTABLE = (
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<id>"),
    (re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{12,}\b", re.I), "<id>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+Z?)?\b"), "<time>"),
    (re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm)?\b", re.I), "<time>"),
    (re.compile(r"\b\d{6,}\b"), "<number>"),
)


class StaleFormError(PolicyError):
    """Observed page no longer contains the form schema used by this dataset."""


class ScenarioBlocked(RuntimeError):
    """The scenario cannot proceed through the observed interface."""


class RepeatedAction(ScenarioBlocked):
    """The same action was attempted too often against an equivalent application state."""


def normalize_text(value: str) -> str:
    for pattern, replacement in UNSTABLE:
        value = pattern.sub(replacement, value)
    return re.sub(r"\s+", " ", value).strip()


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()[:16]


def state_fingerprint(snapshot: dict) -> str:
    """Identify an application state by visible interface, never by URL alone."""
    return digest(json.loads(normalize_text(json.dumps(snapshot, sort_keys=True))))


class ActionLedger:
    """Count identical (scenario, state, tool, arguments) attempts across the whole run."""

    def __init__(self, limit: int, counts: dict[str, int] | None = None):
        self.limit = limit
        self.counts: Counter[str] = Counter(counts or {})
        self.prevented = 0

    def record(self, scenario: str, state: str, tool: str, arguments: object = None) -> str:
        key = digest([scenario, state, tool, arguments])
        if self.counts[key] >= self.limit:
            self.prevented += 1
            raise RepeatedAction(f"Repeated {tool} against an equivalent application state")
        self.counts[key] += 1
        return key


def browser_crashed(exc: BaseException) -> bool:
    message = str(exc).lower()
    return isinstance(exc, PlaywrightError) and any(
        marker in message for marker in ("has been closed", "crashed", "connection closed",
                                         "browser closed", "target closed")
    )


def classify_failure(exc: BaseException) -> FailureClass:
    """Map an exception to a recovery policy. Order matters: subclasses come first."""
    if isinstance(exc, BudgetExceeded):
        return "budget_exhausted"
    if isinstance(exc, StaleFormError):
        return "recoverable"
    if isinstance(exc, ScenarioBlocked):
        return "scenario_blocked"
    if isinstance(exc, ValidationError):
        return "recoverable"
    if isinstance(exc, PolicyError):
        return "requires_authorization"
    if isinstance(exc, PlaywrightTimeout):
        return "recoverable"
    if isinstance(exc, PlaywrightError):
        if any(marker in str(exc).lower() for marker in UNAVAILABLE):
            return "application_unavailable"
        return "recoverable"
    status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if status in {401, 403}:
        return "requires_human_input"
    if status in {408, 429, 500, 502, 503, 504}:
        return "recoverable"
    if isinstance(exc, SiteNotFound):
        return "application_unavailable"
    if isinstance(exc, ConnectionError | TimeoutError):
        return "recoverable"
    return "non_recoverable"
