"""Limits of values, read from sentences and from forms, in one shape so that they can be compared.

Only statements that name a number next to a known field are used. Anything else is left alone: a
limit that was guessed would turn into a wrong test."""
import re
from decimal import Decimal, InvalidOperation

from bugpilot_core.contracts import StrictModel

NUMBER = r"(?P<{0}>\d{{1,3}}(?:[ ,]\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)"
A, B = NUMBER.format("a"), NUMBER.format("b")
BETWEEN = re.compile(rf"\b(?:between|from)\s+{A}\s+(?:and|to)\s+{B}", re.I)
LOWER = re.compile(
    rf"\b(?:at least|minimum(?: length)?(?: of| is)?|not (?:less|shorter|fewer) than|no less than)\s+{A}",
    re.I)
UPPER = re.compile(
    rf"\b(?:at most|maximum(?: length)?(?: of| is)?|up to|no (?:more|longer) than|"
    rf"not (?:exceed|be longer than|be more than)|cannot exceed|not more than)\s+{A}", re.I)
LENGTH = re.compile(r"^\W*(?:characters?|chars?|letters?|digits?|symbols?)\b", re.I)
OPTIONAL = re.compile(r"\b(?:is|are|stays?) optional\b|\bcan be (?:left )?empty\b", re.I)
REQUIRED = re.compile(r"\b(?:is|are) (?:required|mandatory)\b|\bcannot be (?:left )?empty\b|"
                      r"\bmust not be (?:left )?empty\b", re.I)


class Limit(StrictModel):
    """What is said about one field. A length counts characters, a value is the number itself."""
    min_length: int | None = None
    max_length: int | None = None
    min_value: str | None = None
    max_value: str | None = None
    required: bool | None = None

    def said(self) -> dict:
        return self.model_dump(exclude_none=True)


def _number(text: str) -> Decimal:
    return Decimal(re.sub(r"[ ,]", "", text))


def plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


def read_limit(text: str) -> Limit:
    """The limits that a sentence states. Empty when it states none."""
    found = Limit()

    def put(low: Decimal | None, high: Decimal | None, after: str) -> None:
        if LENGTH.match(after):
            if low is not None:
                found.min_length = int(low)
            if high is not None:
                found.max_length = int(high)
        else:
            if low is not None:
                found.min_value = plain(low)
            if high is not None:
                found.max_value = plain(high)

    rest = text
    for match in BETWEEN.finditer(text):
        put(_number(match["a"]), _number(match["b"]), text[match.end():])
        rest = rest.replace(match[0], " ")
    for match in LOWER.finditer(rest):
        put(_number(match["a"]), None, rest[match.end():])
    for match in UPPER.finditer(rest):
        put(None, _number(match["a"]), rest[match.end():])
    if OPTIONAL.search(text):
        found.required = False
    elif REQUIRED.search(text):
        found.required = True
    return found


def of_field(field: dict) -> Limit:
    """The limits that a form shows or that its messages told."""
    def number(name: str) -> str | None:
        try:
            return plain(Decimal(str(field.get(name)))) if field.get(name) not in {None, ""} else None
        except InvalidOperation:
            return None

    numeric = field.get("kind") in {"number", "range"}
    return Limit(
        min_length=field["min_length"] if (field.get("min_length") or -1) > 0 else None,
        max_length=field["max_length"] if (field.get("max_length") or -1) > 0 else None,
        min_value=number("min_value") if numeric else None,
        max_value=number("max_value") if numeric else None,
        required=bool(field.get("required")))


def of_schema(schema: dict, required: bool) -> Limit:
    """The limits of one property in an API specification."""
    def number(name: str) -> str | None:
        value = schema.get(name)
        return plain(Decimal(str(value))) if isinstance(value, int | float) else None

    return Limit(
        min_length=schema.get("minLength"), max_length=schema.get("maxLength"),
        min_value=number("minimum"), max_value=number("maximum"), required=required)


WORDS = {"min_length": "shortest length", "max_length": "longest length", "min_value": "lowest value",
         "max_value": "highest value", "required": "required"}


def differences(one: Limit, other: Limit) -> list[tuple[str, object, object]]:
    """Where two statements about the same field disagree. Silence is not a disagreement."""
    left, right = one.said(), other.said()
    return [(WORDS[name], left[name], right[name]) for name in WORDS
            if name in left and name in right and left[name] != right[name]]
