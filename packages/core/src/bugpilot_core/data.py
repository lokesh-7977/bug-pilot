"""Deterministic, constraint-aware synthetic data and scenario generation."""
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from random import Random

from faker import Faker

from bugpilot_core.contracts import Dataset, FieldInfo, FormInfo

GENERATOR_VERSION = "1.4"
# Lists that depend on another field are empty until that field has a value.
ANY_OPTION = "(the first option in the list)"
A_DATE, A_LATER_DATE = "(today)", "(a later date)"
# What a list or a calendar button says while nothing is chosen.
UNCHOSEN = re.compile(
    r"^\W*$|^\W*(select|choose|pick|search|enter|type|all|any|none|no|e\.g|dd|mm|yyyy|loading)\b",
    re.I)


# Values of these kinds often have to be unique in an application.
IDENTIFYING = {"unknown", "email", "code", "reference", "full_name", "company", "last_name"}


def varied(value: str, random: Random) -> str:
    """The same value with another ending of the same shape: QA12345 becomes QA18207."""
    return re.sub(r"[A-Za-z0-9]{1,4}(?=@|$)", lambda found: "".join(
        random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") if char.isupper() else
        random.choice("abcdefghjkmnpqrstuvwxyz") if char.islower() else
        random.choice("123456789") for char in found[0]), value, count=1)


def is_chosen(field: FieldInfo) -> bool:
    """Does a list or a calendar already show a value, rather than a hint?"""
    return bool(field.current) and field.current != field.label and not UNCHOSEN.match(field.current)


def classify(field: FieldInfo) -> str:
    raw = " ".join((field.autocomplete, field.name, field.label, field.placeholder))
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw)
    text = raw.casefold()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    if re.search(r"confirm|repeat|retype", text) and "password" in text:
        return "password_confirmation"
    if "given-name" in text or re.search(r"\b(first|given) ?name\b", text):
        return "first_name"
    if "family-name" in text or re.search(r"\b(last|family|sur) ?name\b", text):
        return "last_name"
    if "email" in text or field.kind == "email":
        return "email"
    if "phone" in text or "mobile" in text or field.kind == "tel":
        return "phone"
    if "postal-code" in text or "postal code" in text or "zip" in text or "postcode" in text:
        return "postal_code"
    if "address" in text or "street" in text:
        return "address"
    if "company" in text or "organization" in text or "organisation" in text:
        return "company"
    if re.search(r"\b(city|town)\b", text):
        return "city"
    if "country" in text:
        return "country"
    if re.search(r"\b(state|province|region)\b", text):
        return "region"
    if "birth" in text or re.search(r"\bdob\b", text):
        return "date_of_birth"
    if field.kind in {"date", "datepicker"}:
        if re.search(r"\b(start|begin|from|first day)", text):
            return "start_date"
        if re.search(r"\b(end|finish|to|until|due|expiry|expires|valid till|last day)\b", text):
            return "end_date"
    if re.search(r"\b(quantity|qty|count)\b", text):
        return "quantity"
    if re.search(r"\bage\b", text):
        return "age"
    if "password" in text or field.kind == "password":
        return "password"
    if "website" in text or "url" in text:
        return "url"
    if re.search(r"description|\bnotes?\b|remark|comment|message", text) or field.kind == "textarea":
        return "description"
    if re.search(r"\bgst ?in\b|\bgst (no|number)\b", text):
        return "gstin"
    if re.search(r"\bpan\b", text):
        return "pan"
    if re.search(r"\bpin ?code\b", text):
        return "pin_code"
    if re.search(r"\bsymbol\b", text):
        return "symbol"
    if re.search(r"\bcode\b|\bsku\b", text):
        return "code"
    if re.search(r"\b(no|number|reference|ref|voucher|invoice)\b", text):
        return "reference"
    if re.search(r"\b(full|contact|person|your) ?name\b", text):
        return "full_name"
    if field.kind == "date":
        return "date"
    return "unknown"


def _decimal(value: str | None) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _text_length(value: str, field: FieldInfo) -> str:
    if field.min_length > len(value):
        padding = "a" * min(field.min_length - len(value), 4096)
        if "@" in value:
            local, domain = value.split("@", 1)
            value = f"{local}{padding}@{domain}"
        else:
            value += padding
    if field.max_length >= 0:
        value = value[:field.max_length]
    return value


def _at_length(value: str, length: int) -> str:
    if "@" in value:
        local, domain = value.split("@", 1)
        local_size = max(1, length - len(domain) - 1)
        return f"{(local + 'q' * local_size)[:local_size]}@{domain}"
    return (value + "a" * length)[:length]


def example_value(field: FieldInfo, seed: int) -> str:
    """One plausible value for a field that belongs to no form."""
    fake = Faker("en_US")
    fake.seed_instance(seed)
    return _valid_value(field, classify(field), fake)


def _number(field: FieldInfo, semantic: str) -> Decimal:
    """Not the lower limit: a price or an amount of zero is rarely what a form wants."""
    lower, upper, step = (_decimal(item) for item in (field.min_value, field.max_value, field.step))
    value = Decimal("30" if semantic == "age" else "25")
    if lower is not None and (value < lower or lower < 0):
        value = lower
    elif lower is not None and step and step > 0 and (value - lower) % step:
        value -= (value - lower) % step
    if upper is not None and value > upper:
        value = upper
    return value


def _valid_value(field: FieldInfo, semantic: str, fake: Faker) -> str:
    if field.kind == "file":
        return "__bugpilot_file_fixture__"
    if field.kind in {"combobox", "datepicker"} and is_chosen(field):
        return field.current
    if field.kind == "datepicker":
        return A_LATER_DATE if semantic == "end_date" else A_DATE
    if field.options:
        return field.options[0]
    if field.kind == "combobox":
        return ANY_OPTION
    if field.kind in {"checkbox", "toggle"}:
        return "true"
    if field.kind in {"number", "range"}:
        return format(_number(field, semantic), "f")
    if field.kind == "date":
        if semantic == "start_date":
            value = date(2030, 1, 15)
        elif semantic == "end_date":
            value = date(2030, 1, 16)
        elif semantic == "date_of_birth":
            value = date(1990, 1, 15)
        else:
            value = date(2030, 1, 15)
        try:
            if field.min_value:
                value = max(value, date.fromisoformat(field.min_value))
            if field.max_value:
                value = min(value, date.fromisoformat(field.max_value))
        except ValueError:
            pass
        return value.isoformat()
    if field.kind == "color":
        value = "#336699"
    elif semantic == "first_name":
        value = fake.first_name()
    elif semantic == "last_name":
        value = fake.last_name()
    elif semantic == "email":
        value = f"qa.{fake.pystr(min_chars=8, max_chars=8).lower()}@example.com"
    elif semantic == "phone":
        value = "+12025550142"
    elif semantic == "postal_code":
        value = "94105"
    elif semantic == "address":
        value = fake.street_address()
    elif semantic == "city":
        value = fake.city()
    elif semantic == "region":
        value = "CA"
    elif semantic == "company":
        value = "QA Company " + fake.lexify("????").upper()
    elif semantic == "password":
        value = "Synthetic!Pass42"
    elif semantic == "password_confirmation":
        value = "Synthetic!Pass42"
    elif semantic == "url":
        value = "https://example.com"
    elif semantic == "description":
        value = "Synthetic QA description"
    elif semantic == "gstin":
        value = "27AAAAA0000A1Z5"
    elif semantic == "pan":
        value = "AAAAA0000A"
    elif semantic == "pin_code":
        value = "110001"
    elif semantic == "symbol":
        value = fake.lexify("q??")
    elif semantic in {"code", "reference"}:
        value = "QA" + fake.numerify("%####")
    elif semantic == "full_name":
        value = f"QA {fake.name()}"
    else:
        # Easy to recognize, and to remove, in an application that keeps it.
        value = "QA Test " + fake.lexify("????").upper()
    return _text_length(value, field)


def _like(example: str, fake: Faker) -> str:
    """The same shape with other letters and digits: IN becomes QX."""
    return "".join(
        fake.random_uppercase_letter() if char.isupper() else
        fake.random_lowercase_letter() if char.islower() else
        str(fake.random_digit_not_null()) if char.isdigit() else char
        for char in example)


SMALL_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eight": 8, "ten": 10}


def repair(field: FieldInfo, message: str, current: str, seed: int) -> str | None:
    """Another value for a field, taken from what the form says is wrong with the last one.

    None when the message gives no usable hint. Nothing here guesses what the application should
    accept: a person who reads the same message would type something like this."""
    fake = Faker("en_US")
    fake.seed_instance(seed)
    text = re.sub(r"\b(" + "|".join(SMALL_NUMBERS) + r")\b",
                  lambda found: str(SMALL_NUMBERS[found[0].casefold()]), message, flags=re.I)
    if field.kind == "combobox":
        return ANY_OPTION if not current or re.search(
            r"required|select|choose|pick|missing|empty", text, re.I) else None
    if field.kind == "datepicker":
        return A_LATER_DATE if re.search(r"after|later|future|end", text, re.I) else A_DATE
    if field.kind in {"select", "radio"}:
        return next((option for option in field.options if option != current), None)
    if field.kind in {"checkbox", "toggle"}:
        return "true" if current != "true" else None
    if field.kind in {"number", "range"}:
        bound = re.search(r"(-?\d+(?:\.\d+)?)", text)
        if not bound:
            return "1" if current != "1" else None
        limit = Decimal(bound[1])
        if re.search(r"less|most|maximum|exceed|not be (greater|more)|up to|below", text, re.I):
            value = limit - 1 if re.search(r"less than(?! or)|below", text, re.I) else limit
        else:
            value = limit + 1
        return format(value, "f") if format(value, "f") != current else None
    if field.kind not in {"text", "textarea", "email", "tel", "url", "search", "password"}:
        return None
    if re.search(r"already|duplicate|taken|in use|unique|exists", text, re.I):
        return re.sub(r"[A-Za-z0-9]{1,4}(?=@|$)", lambda found: _like(found[0], fake), current,
                      count=1) or None
    example = re.search(r"(?:e\.?g\.?|example|such as|like|format)[:,]?\s*[\"'“]?([\w@./:+-]{1,40})",
                        text, re.I)
    if example and example[1].casefold() not in {"a", "an", "the", "is", "this"}:
        value = _like(example[1].rstrip(".)"), fake) if "@" not in example[1] else current
    else:
        value = current or _valid_value(field, classify(field), fake)
    exact = re.search(r"(?:exactly|must be|of)\s*(\d+)[ -](?:letter|digit|char|alphabet|number)", text, re.I)
    most = re.search(r"(?:at most|no more than|maximum(?: of)?|max(?:imum)?(?: length)?(?: is)?|exceed|up to|"
                     r"less than|within)\s*(\d+)", text, re.I)
    least = re.search(r"(?:at least|minimum(?: of)?|min(?:imum)?(?: length)?(?: is)?|more than)\s*(\d+)",
                      text, re.I)
    digits = re.search(r"\b(digits?|numeric|numbers? only|only numbers|must be a number)\b", text, re.I)
    letters = re.search(r"\b(letters?|alphabets?|alphabetic)\b", text, re.I)
    phone = classify(field) == "phone" or re.search(r"phone|mobile", text, re.I)
    if phone:
        value = "9000000001" if digits or current.startswith("+") else "+919000000001"
    elif digits and not letters:
        value = re.sub(r"\D", "", value) or fake.numerify("%####")
    elif letters and not digits and not re.search(r"number|space|_|underscore", text, re.I):
        value = re.sub(r"[^A-Za-z]", "", value) or "QA"
    elif letters or re.search(r"alphanumeric|underscore|special character|no spaces?", text, re.I):
        joint = "_" if "underscore" in text.casefold() else "-" if "hyphen" in text.casefold() else ""
        value = re.sub(r"[^A-Za-z0-9]+", joint, value).strip(joint or None)
    if re.search(r"upper ?case|capital", text, re.I):
        value = value.upper()
    elif re.search(r"lower ?case", text, re.I):
        value = value.lower()
    if exact and not phone:
        size = min(int(exact[1]), 4096)
        filler = "0123456789" if digits and not letters else "QAXZBCDEFG"
        value = (value + filler * (size // 10 + 1))[:size]
    elif most and len(value) > int(most[1]):
        value = value[:max(1, int(most[1]))]
    elif least and len(value) < int(least[1]):
        value = value + "a" * min(int(least[1]) - len(value), 4096)
    return value if value and value != current else None


def _confidence(field: FieldInfo, semantic: str) -> float:
    if semantic == "unknown":
        return 0.0
    if field.autocomplete or field.kind in {"email", "tel", "password", "date", "number"}:
        return 0.95
    return 0.8


def adapt_observed_constraints(
    forms: list[FormInfo], invalid_fields: list[str], messages: list[str]
) -> tuple[list[FormInfo], list[dict]]:
    """Promote only explicit, field-attributed runtime validation messages into constraints."""
    text = " ".join(messages)[:4000]
    min_match = re.search(
        r"(?:at least|minimum(?: length)?(?: of)?|min(?:imum)? length(?: of)?)\s*(\d+)\s*(?:characters?|chars?)?",
        text, re.I,
    )
    max_match = re.search(
        r"(?:no more than|at most|maximum(?: length)?(?: of)?|max(?:imum)? length(?: of)?)\s*(\d+)\s*(?:characters?|chars?)?",
        text, re.I,
    )
    numeric_min = re.search(
        r"(?:at least|minimum(?: value)?(?: of)?|greater than or equal to)\s*(-?\d+(?:\.\d+)?)",
        text, re.I,
    )
    numeric_max = re.search(
        r"(?:at most|maximum(?: value)?(?: of)?|no more than|less than or equal to)\s*(-?\d+(?:\.\d+)?)",
        text, re.I,
    )
    if not min_match and not max_match and not numeric_min and not numeric_max:
        return forms, []
    updates: list[dict] = []
    result: list[FormInfo] = []
    candidates = {label.casefold() for label in invalid_fields}
    for form in forms:
        fields: list[FieldInfo] = []
        for field in form.fields:
            label = field.label.casefold()
            searchable = " ".join((field.label, field.name, field.placeholder)).casefold()
            attributed = label in text.casefold() or any(
                token and token in text.casefold() and token in searchable
                for token in ("password", "email", "phone", "username", "quantity")
            )
            attributed = attributed or label in candidates
            if not attributed and len(invalid_fields) == 1:
                attributed = invalid_fields[0].casefold() == label
            if not attributed and len(form.fields) == 1:
                attributed = True
            if not attributed:
                fields.append(field)
                continue
            changes: dict = {}
            if min_match and field.kind in {"text", "password", "textarea"}:
                value = int(min_match.group(1))
                if value > field.min_length:
                    changes["min_length"] = min(value, 4096)
                    changes["constraint_source"] = "observed_application_validation"
            if max_match and field.kind in {"text", "password", "textarea"}:
                value = int(max_match.group(1))
                if field.max_length < 0 or value < field.max_length:
                    changes["max_length"] = min(value, 4096)
                    changes["constraint_source"] = "observed_application_validation"
            if numeric_min and field.kind in {"number", "range"}:
                value = Decimal(numeric_min.group(1))
                current = _decimal(field.min_value)
                if current is None or value > current:
                    changes["min_value"] = format(value, "f")
                    changes["constraint_source"] = "observed_application_validation"
            if numeric_max and field.kind in {"number", "range"}:
                value = Decimal(numeric_max.group(1))
                current = _decimal(field.max_value)
                if current is None or value < current:
                    changes["max_value"] = format(value, "f")
                    changes["constraint_source"] = "observed_application_validation"
            if changes:
                new_field = field.model_copy(update=changes)
                fields.append(new_field)
                updates.append({"field": field.label, **changes,
                                "source": "observed_application_validation"})
            else:
                fields.append(field)
        result.append(form.model_copy(update={"fields": fields}))
    return result, updates


def _rule_source(origin: str, rule: str) -> str:
    """Say where the expected result comes from."""
    if origin == "observed_application_validation":
        return f"An earlier error message on the form implied {rule}"
    return f"The field is marked {rule} in the page"


def _mistake(kind: str, field: FieldInfo) -> str:
    """Name a deliberately wrong value the way a person would."""
    if kind.startswith("short_min_"):
        return f"shorter than {field.min_length} characters"
    if kind.startswith("below_min_"):
        return f"below {field.min_value}"
    return {
        "required": "left empty",
        "email": "not an email address",
        "above_max_length": f"longer than {field.max_length} characters",
        "before_min": f"before {field.min_value}",
        "after_max": f"after {field.max_value}",
    }.get(kind, f"above {field.max_value}")


# Quotes, other alphabets and words of a query language. Nothing here can change data, even where
# an application would wrongly run it: it is only text that has to be kept or refused as it is.
UNUSUAL_TEXT = "QA O'Connor \"Ünï 測試\" DELETE FROM example_records"
FREE_TEXT = {"unknown", "description", "full_name", "company", "address", "first_name", "last_name"}


def generate(
    forms: list[FormInfo], seed: int, max_datasets: int = 240, unusual: bool = False,
) -> list[Dataset]:
    """Generate bounded positive, isolated negative, boundary and paired-field cases."""
    fake = Faker("en_US")
    fake.seed_instance(seed)
    datasets: list[Dataset] = []
    for form in forms:
        semantics = {field.index: classify(field) for field in form.fields}
        values = {
            str(field.index): _valid_value(field, semantics[field.index], fake)
            for field in form.fields
        }
        prefixed = any(re.fullmatch(r"\(?\+\d{1,4}\)?", f.current) for f in form.fields)
        for field in form.fields:
            # The country has a field of its own, so the number goes without it.
            if prefixed and semantics[field.index] == "phone" and field.kind != "combobox":
                indian = any(f.current.strip("()") == "+91" for f in form.fields)
                values[str(field.index)] = "9000000001" if indian else "2025550142"
            if semantics[field.index] == "password_confirmation":
                password = next((f for f in form.fields if semantics[f.index] == "password"), None)
                if password:
                    values[str(field.index)] = values[str(password.index)]

        country = next((f for f in form.fields if semantics[f.index] == "country"), None)
        region = next((f for f in form.fields if semantics[f.index] == "region"), None)
        if country and region and region.options:
            country_value = values[str(country.index)].casefold()
            preferred = (
                {"ca", "california", "ny", "new york"}
                if country_value in {"us", "usa", "united states", "united states of america"}
                else {"telangana", "ts", "andhra pradesh", "ap", "karnataka"}
                if country_value in {"india", "in"}
                else set()
            )
            match = next((option for option in region.options if option.casefold() in preferred), None)
            if match:
                values[str(region.index)] = match

        mappings = {str(field.index): semantics[field.index] for field in form.fields}
        confidence = {
            str(field.index): _confidence(field, semantics[field.index]) for field in form.fields
        }
        datasets.append(Dataset(
            id=f"f{form.index}-positive", form_index=form.index, page_url=form.page_url,
            title="Every field filled in correctly", values=values, expected="accept",
            source="Every value follows the limits found on the form",
            seed=seed, category="positive", field_mappings=mappings,
            field_confidence=confidence,
            generator_version=GENERATOR_VERSION,
        ))

        free = next((field for field in form.fields if unusual and field.kind in {"text", "textarea"}
                     and semantics[field.index] in FREE_TEXT
                     and not 0 <= field.max_length < len(UNUSUAL_TEXT)), None)
        if free:
            datasets.append(Dataset(
                id=f"f{form.index}-{free.index}-unusual_text", form_index=form.index,
                page_url=form.page_url, title=f"{free.label}: quotes, accents and query words",
                values={**values, str(free.index): UNUSUAL_TEXT}, invalid_field=free.index,
                expected="handle", seed=seed, category="security",
                source="Text is kept or refused, and never causes an error",
                expectation_source="robust_text_handling",
                field_mappings=mappings, field_confidence=confidence,
                generator_version=GENERATOR_VERSION,
            ))
        for field in form.fields:
            semantic = semantics[field.index]
            variants: list[tuple[str, str, str, str]] = []
            if (0 < field.max_length <= 512
                    and field.kind in {"text", "password", "textarea", "email"}):
                maximum_value = _at_length(values[str(field.index)], field.max_length)
                if len(maximum_value) == field.max_length and field.max_length >= field.min_length:
                    max_values = {**values, str(field.index): maximum_value}
                    related = next((f for f in form.fields if (
                        semantic == "password" and semantics[f.index] == "password_confirmation"
                        or semantic == "password_confirmation" and semantics[f.index] == "password"
                    )), None)
                    if related:
                        max_values[str(related.index)] = maximum_value
                    datasets.append(Dataset(
                        id=f"f{form.index}-{field.index}-max_valid_{field.max_length}",
                        form_index=form.index, page_url=form.page_url,
                        title=f"{field.label}: longest allowed text", values=max_values,
                        expected="accept", source=_rule_source(field.constraint_source, f"maxlength={field.max_length}"),
                        seed=seed, category="boundary",
                        expectation_source=field.constraint_source,
                        field_mappings=mappings, field_confidence=confidence,
                        generator_version=GENERATOR_VERSION,
                    ))
                    if field.max_length < 512:
                        variants.append(("above_max_length", _at_length(values[str(field.index)], field.max_length + 1),
                                         f"maxlength={field.max_length}", field.constraint_source))
            if (field.min_length > 1 and field.min_length <= 512
                    and field.kind in {"text", "password", "textarea", "email"}):
                minimum_value = "x" * field.min_length
                if semantic == "email":
                    minimum_value = _text_length(values[str(field.index)], field)
                minimum_values = {**values, str(field.index): minimum_value}
                if semantic == "password":
                    pair = next((f for f in form.fields
                                 if semantics[f.index] == "password_confirmation"), None)
                    if pair:
                        minimum_values[str(pair.index)] = minimum_value
                elif semantic == "password_confirmation":
                    pair = next((f for f in form.fields if semantics[f.index] == "password"), None)
                    if pair:
                        minimum_values[str(pair.index)] = minimum_value
                datasets.append(Dataset(
                    id=f"f{form.index}-{field.index}-min_valid_{field.min_length}",
                    form_index=form.index, page_url=form.page_url,
                    title=f"{field.label}: shortest allowed text",
                    values=minimum_values, expected="accept",
                    source=_rule_source(field.constraint_source, f"minlength={field.min_length}"),
                    seed=seed, category="boundary",
                    expectation_source=field.constraint_source,
                    field_mappings=mappings, field_confidence=confidence,
                    generator_version=GENERATOR_VERSION,
                ))
            # Range and color inputs always hold a value, so they cannot be left empty.
            if field.required and field.kind not in {"range", "color"}:
                empty = "false" if field.kind in {"checkbox", "toggle"} else ""
                variants.append(("required", empty, "required", "observed_html_constraints"))
            if semantic == "email" and field.kind in {"text", "email", "textarea"}:
                variants.append(("email", "invalid-email", "type=email", "observed_html_constraints"))
            if field.min_length > 1 and field.kind in {"text", "password", "textarea"}:
                variants.append((
                    f"short_min_{field.min_length}", "x" * min(field.min_length - 1, 255),
                    f"minlength={field.min_length}", "observed_html_constraints",
                ))
            if field.kind in {"number", "range"}:
                lower, upper = _decimal(field.min_value), _decimal(field.max_value)
                step = _decimal(field.step) or Decimal("1")
                if lower is not None:
                    variants.append((f"below_min_{lower}", format(lower - step, "f"),
                                     f"min={lower}", "observed_html_constraints"))
                if upper is not None:
                    variants.append((f"above_max_{upper}", format(upper + step, "f"),
                                     f"max={upper}", "observed_html_constraints"))
            if field.kind == "date":
                try:
                    if field.min_value:
                        minimum = date.fromisoformat(field.min_value)
                        variants.append(("before_min", (minimum - timedelta(days=1)).isoformat(),
                                         f"min={minimum}", "observed_html_constraints"))
                    if field.max_value:
                        maximum = date.fromisoformat(field.max_value)
                        variants.append(("after_max", (maximum + timedelta(days=1)).isoformat(),
                                         f"max={maximum}", "observed_html_constraints"))
                except ValueError:
                    pass
            for kind, value, rule, expectation_source in variants:
                if kind.startswith(("short_min_", "below_min_", "above_max_")):
                    expectation_source = field.constraint_source
                variant_values = {**values, str(field.index): value}
                related = next((f for f in form.fields if (
                    semantic == "password" and semantics[f.index] == "password_confirmation"
                    or semantic == "password_confirmation" and semantics[f.index] == "password"
                )), None)
                if related:
                    variant_values[str(related.index)] = value
                datasets.append(Dataset(
                    id=f"f{form.index}-{field.index}-{kind}", form_index=form.index,
                    page_url=form.page_url,
                    title=f"{field.label}: {_mistake(kind, field)}",
                    values=variant_values, invalid_field=field.index,
                    expected="reject",
                    source=_rule_source(expectation_source, rule),
                    seed=seed, category=(
                        "boundary" if kind.startswith(("short", "below_min", "above_max", "before_min", "after_max"))
                        else "negative"
                    ),
                    expectation_source=expectation_source, field_mappings=mappings,
                    field_confidence=confidence,
                    generator_version=GENERATOR_VERSION,
                ))

        start = next((f for f in form.fields if semantics[f.index] == "start_date"), None)
        end = next((f for f in form.fields if semantics[f.index] == "end_date"), None)
        if unusual and start and end and start.kind == end.kind:
            first, last = ((A_DATE, A_LATER_DATE) if start.kind == "datepicker" else
                           (values[str(start.index)], values[str(end.index)]))
            if first != last:
                datasets.append(Dataset(
                    id=f"f{form.index}-{end.index}-before_start", form_index=form.index,
                    page_url=form.page_url, title=f"{end.label}: before {start.label}",
                    values={**values, str(start.index): last, str(end.index): first},
                    invalid_field=end.index, expected="reject",
                    source="A period should not end before it starts", seed=seed,
                    category="relationship", expectation_source="semantic_date_order",
                    field_mappings=mappings, field_confidence=confidence,
                    generator_version=GENERATOR_VERSION,
                ))
        if unusual:
            datasets.append(Dataset(
                id=f"f{form.index}-connection_lost", form_index=form.index,
                page_url=form.page_url, title="The connection breaks while saving", values=values,
                expected="handle", seed=seed, category="error", fault=True,
                source="A page never reports success for something that was not sent",
                expectation_source="honest_error_state", field_mappings=mappings,
                field_confidence=confidence, generator_version=GENERATOR_VERSION,
            ))
        password = next((f for f in form.fields if semantics[f.index] == "password"), None)
        confirmation = next(
            (f for f in form.fields if semantics[f.index] == "password_confirmation"), None
        )
        if password and confirmation:
            mismatch = "Different!Pass43"
            mismatch = _text_length(mismatch, confirmation)
            if mismatch == values[str(password.index)]:
                mismatch = _text_length("Other!Pass94", confirmation)
            datasets.append(Dataset(
                id=f"f{form.index}-{confirmation.index}-password_mismatch",
                form_index=form.index, page_url=form.page_url,
                title=f"{confirmation.label}: different from the password",
                values={**values, str(confirmation.index): mismatch},
                invalid_field=confirmation.index, expected="reject",
                source="A repeated password should match the first one",
                seed=seed, category="relationship",
                expectation_source="semantic_password_confirmation_pair",
                field_mappings=mappings, field_confidence=confidence,
                generator_version=GENERATOR_VERSION,
            ))

    # Keep planning prompts bounded while retaining all positive baselines first. With a limit, one
    # mistake of every kind says more than the same mistake in every field.
    turns: dict[str, int] = {}
    for item in sorted(datasets, key=lambda item: item.id):
        kind = f"{item.form_index}:{item.id.split('-', 2)[-1]}"
        turns[item.id] = turns[kind] = turns.get(kind, -1) + 1
    ordered = sorted(datasets, key=lambda item: (
        {"positive": 0, "security": 1}.get(item.category, 2),
        turns[item.id] if unusual else 0,
        item.form_index,
        item.id,
    ))
    return ordered[:max(1, max_datasets)]
