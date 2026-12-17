"""Read OpenAPI documents, compare versions, and derive API tests from them."""
import hashlib
import json
import re
from typing import Any

import yaml

from bugpilot_core.cases import ApiRequest, ApiSpec, Assertion

METHODS = ("get", "head", "options", "post", "put", "patch", "delete")
MAX_DOCUMENT = 3_000_000
MAX_DEPTH = 12
MAX_OPERATIONS = 300


class ContractError(ValueError):
    pass


def parse(content: str) -> dict:
    if len(content) > MAX_DOCUMENT:
        raise ContractError("The specification is larger than 3 MB")
    try:
        # JSON is also YAML, but the JSON parser is much faster.
        document = json.loads(content)
    except ValueError:
        try:
            document = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise ContractError("This is neither valid JSON nor valid YAML") from exc
    if not isinstance(document, dict) or not (document.get("openapi") or document.get("swagger")):
        raise ContractError("This is not an OpenAPI or Swagger document")
    if not isinstance(document.get("paths"), dict) or not document["paths"]:
        raise ContractError("The specification describes no paths")
    # YAML reads unquoted response codes as numbers. JSON storage needs text keys throughout.
    return json.loads(json.dumps(document, default=str))


def content_hash(document: dict) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()


def resolve(document: dict, node: Any, depth: int = 0, seen: tuple[str, ...] = ()) -> Any:
    """Inline local references. Recursive or very deep parts accept anything."""
    if depth > MAX_DEPTH * 3:
        return {}
    if isinstance(node, list):
        return [resolve(document, item, depth + 1, seen) for item in node]
    if not isinstance(node, dict):
        return node
    reference = node.get("$ref")
    if isinstance(reference, str):
        if not reference.startswith("#/") or reference in seen or len(seen) > MAX_DEPTH:
            return {}
        found: Any = document
        for part in reference[2:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            found = found.get(key, {}) if isinstance(found, dict) else {}
        return resolve(document, found, depth + 1, (*seen, reference))
    result = {key: resolve(document, value, depth + 1, seen) for key, value in node.items()}
    if result.pop("nullable", False) is True and isinstance(result.get("type"), str):
        result["type"] = [result["type"], "null"]
        if "enum" in result and None not in result["enum"]:
            result["enum"] = [*result["enum"], None]
    # OpenAPI 3.0 writes these as booleans; JSON Schema expects numbers.
    for flag, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
        if isinstance(result.get(flag), bool) and result.pop(flag) and bound in result:
            result[flag] = result.pop(bound)
    return result


def base_path(document: dict) -> str:
    """The path that comes before every operation, without the host."""
    if document.get("swagger"):
        return str(document.get("basePath") or "").rstrip("/")
    servers = document.get("servers") or []
    url = str(servers[0].get("url", "")) if servers and isinstance(servers[0], dict) else ""
    path = re.sub(r"^[a-z]+://[^/]*", "", url)
    return "" if "{" in path else path.rstrip("/")


def _json_content(content: Any) -> dict:
    for kind, value in (content or {}).items():
        if "json" in kind and isinstance(value, dict):
            return value
    return {}


def _operation(document: dict, path: str, method: str, raw: dict, shared: list) -> dict:
    swagger = bool(document.get("swagger"))
    operation = resolve(document, raw)
    parameters = [p for p in {
        (p.get("in"), p.get("name")): p for p in [*shared, *operation.get("parameters", [])]
        if isinstance(p, dict)
    }.values()]
    body, body_required, example = None, False, None
    if swagger:
        for parameter in parameters:
            if parameter.get("in") == "body":
                body, body_required = parameter.get("schema"), bool(parameter.get("required"))
    else:
        request = operation.get("requestBody") or {}
        media = _json_content(request.get("content"))
        body, body_required = media.get("schema"), bool(request.get("required"))
        example = media.get("example")
        if example is None and media.get("examples"):
            example = next(iter(media["examples"].values()), {}).get("value")
    responses = {}
    for code, response in (operation.get("responses") or {}).items():
        if isinstance(response, dict):
            responses[str(code)] = (
                response.get("schema") if swagger
                else _json_content(response.get("content")).get("schema")
            )
    security = raw.get("security", document.get("security"))
    return {
        "id": f"{method.upper()} {path}", "method": method.upper(), "path": path,
        "summary": str(operation.get("summary") or operation.get("operationId") or ""),
        "tag": str((operation.get("tags") or [""])[0]),
        "parameters": [p for p in parameters if p.get("in") in {"path", "query", "header"}],
        "body": body, "body_required": body_required, "example": example, "responses": responses,
        "secured": bool(security) and {} not in security,
        "deprecated": bool(operation.get("deprecated")),
    }


def operations(document: dict) -> list[dict]:
    """Every operation in one shape, for both OpenAPI 3 and Swagger 2."""
    found = []
    for path, item in document["paths"].items():
        if not isinstance(item, dict):
            continue
        shared = resolve(document, item.get("parameters", []))
        for method in METHODS:
            if isinstance(item.get(method), dict):
                found.append(_operation(document, path, method, item[method], shared))
    return found[:MAX_OPERATIONS]


# Comparing versions

def _types(schema: dict) -> set[str]:
    kind = schema.get("type")
    found = {item for item in (kind if isinstance(kind, list) else [kind]) if item}
    if "number" in found:
        found.add("integer")
    return found


class _Changes(list[dict]):
    def note(self, breaking: bool, where: str, message: str) -> None:
        self.append({"severity": "breaking" if breaking else "compatible",
                     "where": where, "message": message})


def _compare_schema(
    before: Any, after: Any, where: str, response: bool, changes: _Changes, depth: int = 0,
) -> None:
    """A reader breaks when answers hold something new, a sender when its input is refused."""
    if not isinstance(before, dict) or not isinstance(after, dict) or depth > MAX_DEPTH:
        return
    old, new = _types(before), _types(after)
    if old and new and old != new:
        changes.note(bool(new - old) if response else bool(old - new), where,
                     f"Type changed from {'/'.join(sorted(old))} to {'/'.join(sorted(new))}")
    if before.get("enum") and after.get("enum"):
        gone = [v for v in before["enum"] if v not in after["enum"]]
        added = [v for v in after["enum"] if v not in before["enum"]]
        if gone:
            changes.note(not response, where, f"Allowed values removed: {', '.join(map(str, gone))}")
        if added:
            changes.note(response, where, f"Allowed values added: {', '.join(map(str, added))}")
    was, now = before.get("properties") or {}, after.get("properties") or {}
    needed_before, needed_after = set(before.get("required") or []), set(after.get("required") or [])
    for name in was.keys() - now.keys():
        changes.note(response, where, f"Field {name} is no longer "
                                      f"{'returned' if response else 'described'}")
    for name in now.keys() - was.keys():
        required = not response and name in needed_after
        changes.note(required, where, f"New {'required ' if required else ''}field {name}")
    for name in was.keys() & now.keys():
        if not response and name in needed_after - needed_before:
            changes.note(True, where, f"Field {name} became required")
        if response and name in needed_before - needed_after:
            changes.note(True, where, f"Field {name} may now be missing")
        _compare_schema(was[name], now[name], f"{where} › {name}", response, changes, depth + 1)
    if "items" in before and "items" in after:
        _compare_schema(before["items"], after["items"], f"{where}[]", response, changes, depth + 1)


def _compare_operation(name: str, first: dict, second: dict, changes: _Changes) -> None:
    known = {(p["in"], p["name"]): p for p in first["parameters"]}
    current = {(p["in"], p["name"]): p for p in second["parameters"]}
    for place, parameter in current.keys() - known.keys():
        required = bool(current[place, parameter].get("required"))
        changes.note(required, name,
                     f"New {'required ' if required else ''}{place} parameter {parameter}")
    for place, parameter in known.keys() - current.keys():
        changes.note(False, name, f"The {place} parameter {parameter} was removed")
    for pair in known.keys() & current.keys():
        was, now = known[pair], current[pair]
        if now.get("required") and not was.get("required"):
            changes.note(True, name, f"The {pair[0]} parameter {pair[1]} became required")
        _compare_schema(was.get("schema", was), now.get("schema", now), f"{name} › {pair[1]}",
                        False, changes)
    if second["body_required"] and not first["body_required"]:
        changes.note(True, name, "The request body became required")
    _compare_schema(first["body"], second["body"], f"{name} request", False, changes)
    old, new = first["responses"], second["responses"]
    for code in old.keys() - new.keys():
        changes.note(code.startswith("2"), name, f"Response {code} is no longer described")
    for code in new.keys() - old.keys():
        changes.note(False, name, f"New response {code}")
    for code in old.keys() & new.keys():
        _compare_schema(old[code], new[code], f"{name} {code}", True, changes)
    if second["secured"] != first["secured"]:
        changes.note(True, name, "A login is now required" if second["secured"]
                     else "A login is no longer required")


def compare(before: dict, after: dict) -> list[dict]:
    """Differences between two versions, breaking ones first."""
    old = {item["id"]: item for item in operations(before)}
    new = {item["id"]: item for item in operations(after)}
    changes = _Changes()
    for name in old.keys() - new.keys():
        changes.note(True, name, "Operation removed")
    for name in new.keys() - old.keys():
        changes.note(False, name, "Operation added")
    for name in old.keys() & new.keys():
        _compare_operation(name, old[name], new[name], changes)
    return sorted(changes, key=lambda c: (c["severity"] != "breaking", c["where"], c["message"]))


# Deriving tests

FORMATS = {
    "email": "bugpilot@example.com", "uuid": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "date": "2026-01-15", "date-time": "2026-01-15T10:00:00Z", "time": "10:00:00",
    "uri": "https://example.com", "url": "https://example.com", "ipv4": "192.0.2.1",
    "hostname": "example.com", "password": "Bugpilot-Test-1", "byte": "dGVzdA==",
}
REFUSED = "400,404,405,409,415,422"


def merge_all_of(schema: dict) -> dict:
    merged = {key: value for key, value in schema.items() if key != "allOf"}
    for part in schema.get("allOf") or []:
        if isinstance(part, dict):
            part = merge_all_of(part)
            merged = {
                **merged, **part,
                "required": [*merged.get("required", []), *part.get("required", [])],
                "properties": {**merged.get("properties", {}), **part.get("properties", {})},
            }
    return merged


def _number(schema: dict) -> int | float:
    low, high = schema.get("minimum"), schema.get("maximum")
    if low is None and schema.get("exclusiveMinimum") is not None:
        low = schema["exclusiveMinimum"] + 1
    if high is None and schema.get("exclusiveMaximum") is not None:
        high = schema["exclusiveMaximum"] - 1
    value = low if low is not None else 1 if high is None else min(1, high)
    step = schema.get("multipleOf")
    return step * -(-value // step) if step else value


def sample(schema: Any, name: str = "", depth: int = 0) -> Any:
    """A value the schema accepts. Written examples win over made-up values."""
    if not isinstance(schema, dict) or depth > MAX_DEPTH:
        return "test"
    for key in ("example", "default", "const"):
        if schema.get(key) is not None:
            return schema[key]
    if isinstance(schema.get("examples"), list) and schema["examples"]:
        return schema["examples"][0]
    if schema.get("enum"):
        return schema["enum"][0]
    if schema.get("allOf"):
        return sample(merge_all_of(schema), name, depth + 1)
    for key in ("oneOf", "anyOf"):
        if schema.get(key):
            usable = [s for s in schema[key] if isinstance(s, dict) and s.get("type") != "null"]
            return sample(usable[0] if usable else {}, name, depth + 1)
    kinds = _types(schema)
    if "object" in kinds or schema.get("properties"):
        required = set(schema.get("required") or [])
        return {key: sample(value, key, depth + 1)
                for key, value in (schema.get("properties") or {}).items()
                if key in required or not required}
    if "array" in kinds:
        count = min(20, max(1, int(schema.get("minItems") or 1)))
        return [sample(schema.get("items", {}), name, depth + 1) for _ in range(count)]
    if "boolean" in kinds:
        return True
    if "integer" in kinds:
        return _number(schema)
    text = FORMATS.get(str(schema.get("format")))
    if text is None:
        text = FORMATS["email"] if "email" in name.lower() else f"Test {name}".strip()
    text = text.ljust(min(int(schema.get("minLength") or 0), 5000), "x")
    longest = schema.get("maxLength")
    return text if longest is None else text[:longest]


def _wrong(schema: Any) -> Any:
    """A value of a type the schema does not accept, or None when there is none."""
    kinds = _types(schema) if isinstance(schema, dict) else set()
    if not kinds or schema.get("oneOf") or schema.get("anyOf"):
        return None
    if "string" not in kinds:
        return "not-a-valid-value"
    return None if {"object", "array"} & kinds else {"unexpected": True}


def _has_example(parameter: dict) -> bool:
    return any(source.get(key) is not None
               for source in (parameter, parameter.get("schema") or {})
               for key in ("example", "default", "enum", "examples"))


def _operation_tests(prefix: str, contract: str, operation: dict) -> list[dict]:
    tests: list[dict] = []
    path, missing = operation["path"], []
    query: dict[str, Any] = {}
    headers: dict[str, str] = {}
    for parameter in operation["parameters"]:
        name = parameter["name"]
        value = parameter.get("example")
        if value is None:
            value = sample(parameter.get("schema") or parameter, name)
        if parameter["in"] == "path":
            if not _has_example(parameter):
                # Only the person who runs the API knows which records exist.
                missing.append(name)
                value = f"{{{{{name}}}}}"
            path = path.replace(f"{{{name}}}", str(value))
        elif parameter.get("required"):
            if parameter["in"] == "query":
                query[name] = value
            else:
                headers[name] = str(value)
    schema_in = merge_all_of(operation["body"]) if isinstance(operation["body"], dict) else {}
    body = operation["example"]
    if body is None and schema_in:
        body = sample(schema_in)
    base: dict[str, Any] = {
        "method": operation["method"], "path": (prefix + path) or "/", "query": query,
        "headers": headers, "body": body,
    }
    label = operation["summary"] or operation["id"]

    def add(suffix: str, title: str, changes: dict, checks: list[Assertion], category: str,
            priority: str = "medium") -> None:
        title = f"{label}: {title}"[:200]
        tests.append({
            "key": f"{contract}:{operation['id']}:{suffix}"[:200], "title": title,
            "operation": operation["id"], "feature": operation["tag"] or "API",
            "category": category, "priority": priority, "needs": missing,
            "spec": ApiSpec(requests=[ApiRequest(name=title, assertions=checks,
                                                 **{**base, **changes})]),
        })

    success = sorted(code for code in operation["responses"] if code.startswith("2"))
    schema_out = next((operation["responses"][c] for c in success if operation["responses"][c]), None)
    checks = [Assertion(type="status", value=",".join(success) or "2xx")]
    if schema_out:
        checks.append(Assertion(type="schema", value=schema_out))
    reads = operation["method"] in {"GET", "HEAD", "OPTIONS"}
    add("success", "valid request", {}, checks, "positive", "high" if reads else "medium")
    if operation["secured"]:
        add("no-login", "refused without a login", {"authenticated": False},
            [Assertion(type="status", value="401,403")], "access", "high")
    refused = [Assertion(type="status", value=REFUSED)]
    if isinstance(body, dict):
        for name in [n for n in schema_in.get("required") or [] if n in body][:8]:
            add(f"missing-{name}", f"refused without {name}",
                {"body": {k: v for k, v in body.items() if k != name}}, refused, "negative")
        for name, value in list((schema_in.get("properties") or {}).items())[:8]:
            wrong = _wrong(value)
            if name in body and wrong is not None:
                add(f"type-{name}", f"refused with the wrong type of {name}",
                    {"body": {**body, name: wrong}}, refused, "negative")
    for name in query:
        add(f"missing-query-{name}", f"refused without {name}",
            {"query": {k: v for k, v in query.items() if k != name}}, refused, "negative")
    return tests


def generate_tests(document: dict, contract: str) -> list[dict]:
    """Positive, negative and access tests. Nothing here needs a model."""
    prefix = base_path(document)
    return [test for operation in operations(document) if not operation["deprecated"]
            for test in _operation_tests(prefix, contract, operation)]
