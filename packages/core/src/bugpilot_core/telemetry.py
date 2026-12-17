"""Structured JSON logs with redaction. Nothing is sent to an external service."""
import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

from bugpilot_core.security import redact_text

SENSITIVE_KEYS = ("token", "secret", "password", "authorization", "cookie", "api_key", "dsn")
# Usage counters share a word with credentials but are safe, and useful, to log.
COUNTERS = {"tokens", "model_tokens"}


def _redact(_logger: Any, _method: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    for key, value in list(event.items()):
        if key not in COUNTERS and any(word in key.lower() for word in SENSITIVE_KEYS):
            event[key] = "[REDACTED]"
        elif isinstance(value, str):
            event[key] = redact_text(value, 2000)
    return event


def configure_logging(service: str, level: str = "INFO"):
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )
    return structlog.get_logger(service=service)
