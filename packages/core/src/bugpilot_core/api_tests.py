"""Send the requests of an API test and check the answers."""
import json
import re
import time
from contextlib import suppress
from typing import Any

import httpx
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable

from bugpilot_core.budget import Meter
from bugpilot_core.cases import ApiRequest, ApiSpec, Assertion
from bugpilot_core.config import Settings
from bugpilot_core.egress import Gate
from bugpilot_core.environments import (
    SENSITIVE_KEY,
    MissingVariable,
    Scope,
    UnknownLogin,
    fill,
    join,
)
from bugpilot_core.security import check_url

MAX_BODY = 2_000_000
SHOWN_BODY = 4000
SHOWN_HEADERS = {"content-type", "location", "retry-after", "www-authenticate", "allow", "etag",
                 "cache-control", "x-ratelimit-limit", "x-ratelimit-remaining", "link"}
ABSENT = object()
TYPES = {"string": str, "boolean": bool, "array": list, "object": dict, "null": type(None)}


def read_path(value: Any, path: str) -> Any:
    """Follow a path such as data.items[0].id. Returns ABSENT when any part is missing."""
    for name, index in re.findall(r"([^.\[\]]+)|\[(-?\d+)\]", path.removeprefix("$")):
        if index:
            if not isinstance(value, list) or not -len(value) <= int(index) < len(value):
                return ABSENT
            value = value[int(index)]
        elif isinstance(value, dict) and name in value:
            value = value[name]
        else:
            return ABSENT
    return value


def status_matches(expected: Any, actual: int) -> bool:
    for part in str(expected).split(","):
        part = part.strip().lower()
        if part == str(actual) or (part.endswith("xx") and part[0] == str(actual)[0]):
            return True
    return False


def _is_type(value: Any, kind: str) -> bool:
    if kind in {"number", "integer"}:
        return isinstance(value, int if kind == "integer" else int | float
                          ) and not isinstance(value, bool)
    return isinstance(value, TYPES.get(kind, ()))


def compare(op: str, actual: Any, expected: Any) -> bool:
    if op == "exists":
        return actual is not ABSENT
    if op == "absent":
        return actual is ABSENT
    if actual is ABSENT:
        return False
    if op == "equals":
        return actual == expected and isinstance(actual, bool) == isinstance(expected, bool)
    if op == "not_equals":
        return actual != expected
    if op == "contains":
        if isinstance(actual, list | dict):
            return expected in actual
        return str(expected) in str(actual)
    if op == "matches":
        return re.search(str(expected), str(actual)[:10_000]) is not None
    if op == "type":
        return _is_type(actual, str(expected))
    if op == "length":
        return isinstance(actual, str | list | dict) and len(actual) == int(expected)
    with suppress(TypeError, ValueError):
        return float(actual) > float(expected) if op == "above" else float(actual) < float(expected)
    return False


def schema_errors(schema: Any, value: Any) -> list[str]:
    """Differences from the described shape. Nothing is ever downloaded to check it."""
    try:
        Draft202012Validator.check_schema(schema)
        found = Draft202012Validator(schema, registry=Registry()).iter_errors(value)
        return [f"{error.json_path}: {error.message[:200]}" for error, _ in zip(
            found, range(5), strict=False)]
    except SchemaError as exc:
        return [f"The schema in this test is not valid: {exc.message[:200]}"]
    except Unresolvable as exc:
        return [f"The schema in this test refers to something that is missing: {exc}"[:200]]


def _show(value: Any) -> str:
    if value is ABSENT:
        return "nothing"
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= 300 else f"{text[:300]}…"


def check(
    assertion: Assertion, response: httpx.Response, text: str, body: Any, milliseconds: int,
) -> dict:
    """One line of the result: what was checked, what was expected and what came back."""
    op, expected = assertion.op, assertion.value
    if assertion.type == "status":
        return {"name": "Status", "expected": str(expected), "actual": str(response.status_code),
                "passed": status_matches(expected, response.status_code)}
    if assertion.type == "time":
        return {"name": "Answer time", "expected": f"below {expected} ms",
                "actual": f"{milliseconds} ms", "passed": milliseconds < float(expected)}
    if assertion.type == "schema":
        problems = (["The answer is not JSON"] if body is ABSENT
                    else schema_errors(expected, body))
        return {"name": "Shape of the answer", "expected": "Matches the specification",
                "actual": "; ".join(problems) or "Matches the specification",
                "passed": not problems}
    if assertion.type == "header":
        name, actual = assertion.path, response.headers.get(assertion.path, ABSENT)
    elif assertion.type == "body":
        name, actual = "Text of the answer", text
    else:
        name = assertion.path or "Answer"
        actual = ABSENT if body is ABSENT else read_path(body, assertion.path)
    wanted = op.replace("_", " ") + ("" if op in {"exists", "absent"} else f" {_show(expected)}")
    return {"name": name, "expected": wanted, "actual": _show(actual),
            "passed": compare(op, actual, expected)}


class ApiClient:
    """Requests leave through the same gate as the browser, so the same addresses are refused."""

    def __init__(self, settings: Settings, scope: Scope, meter: Meter):
        self.settings, self.scope, self.meter = settings, scope, meter
        self.gate = Gate(scope.api_url, settings)
        self.http: httpx.AsyncClient | None = None

    async def __aenter__(self):
        check_url(self.scope.api_url, self.settings)
        await self.gate.start()
        self.http = httpx.AsyncClient(
            proxy=self.gate.address, timeout=20, follow_redirects=False, trust_env=False,
            headers={"User-Agent": "BugPilot"},
        )
        return self

    async def __aexit__(self, *_):
        if self.http:
            await self.http.aclose()
        await self.gate.stop()

    async def _send(self, item: ApiRequest, values: dict[str, str]) -> tuple[httpx.Response, str, dict]:
        assert self.http
        url = join(self.scope.api_url, fill(item.path, values, escape=True))
        check_url(url, self.settings, self.scope.api_url)
        headers = {name: value for name, value in fill(item.headers, values).items()
                   if name.lower() not in {"host", "content-length", "transfer-encoding"}}
        if item.login:
            login = self.scope.login(item.login)
            added = self.scope.headers(login)
            if not added:
                raise UnknownLogin(f"The login {item.login} only works in a browser. API requests "
                                   "need a token or a password")
            headers |= added
        elif item.authenticated and (secret := self.scope.secrets.get("authorization")):
            headers.setdefault("Authorization", secret)
        body = fill(item.body, values)
        content: dict[str, Any] = {}
        if body is not None and item.content_type != "none":
            content = {"json": body} if item.content_type == "json" else {"data": body}
        self.meter.tool("api_request")
        async with self.http.stream(
            item.method, url, headers=headers,
            params=fill(item.query, values) or None, **content,
        ) as response:
            received = bytearray()
            async for part in response.aiter_bytes():
                received += part
                if len(received) > MAX_BODY:
                    break
        text = bytes(received).decode(response.encoding or "utf-8", errors="replace")
        return response, text, {
            "method": item.method, "url": self.scope.redact(str(response.request.url)),
            "headers": self.scope.redact(headers), "body": self.scope.redact(body),
        }

    async def run(self, spec: ApiSpec, values: dict[str, str] | None = None) -> dict:
        """Run the requests in order. Later ones depend on earlier ones, so a failure stops it.

        Values from answers are added to `values`, where the tests that follow can use them."""
        values = self.scope.values() if values is None else values
        result = await self._run(spec, values)
        # A token is only known as secret after its answer was read.
        return {**result, "steps": self.scope.redact(result["steps"])}

    async def _run(self, spec: ApiSpec, values: dict[str, str]) -> dict:
        steps: list[dict] = []
        checked = False
        for number, item in enumerate(spec.requests):
            title = item.name or f"{item.method} {item.path}"
            step: dict = {"name": title, "status": "passed", "checks": []}
            steps.append(step)
            started = time.monotonic()
            try:
                response, text, step["request"] = await self._send(item, values)
            except (MissingVariable, UnknownLogin) as exc:
                step["status"] = "blocked"
                return {"status": "blocked", "reason": str(exc), "steps": steps}
            except httpx.HTTPError as exc:
                step["status"] = "blocked"
                return {"status": "blocked", "steps": steps, "reason":
                        f"The API did not answer ({type(exc).__name__}). Check its address"}
            milliseconds = round((time.monotonic() - started) * 1000)
            try:
                body = json.loads(text) if text.strip() else ABSENT
            except ValueError:
                body = ABSENT
            step["duration_ms"] = milliseconds
            step["response"] = {
                "status": response.status_code,
                "headers": self.scope.redact({k: v for k, v in response.headers.items()
                                              if k.lower() in SHOWN_HEADERS}),
                "body": self.scope.redact(body if body is not ABSENT and len(text) <= SHOWN_BODY
                                          else text[:SHOWN_BODY]),
            }
            for assertion in item.assertions:
                checked = True
                wanted = assertion.model_copy(update={"value": fill(assertion.value, values)
                                                      if assertion.type != "schema"
                                                      else assertion.value})
                result = check(wanted, response, text, body, milliseconds)
                step["checks"].append({**result, "actual": self.scope.redact(result["actual"])})
            failed = [c for c in step["checks"] if not c["passed"]]
            if failed:
                if (response.status_code in {401, 403} and item.authenticated and not item.login
                        and "authorization" not in self.scope.secrets):
                    step["status"] = "blocked"
                    return {"status": "blocked", "steps": steps, "reason":
                            "The API asks for a login. Add a secret named authorization "
                            "to the environment"}
                step["status"] = "failed"
                first = failed[0]
                return {
                    "status": "failed", "steps": steps, "signature": f"{number}:{first['name']}",
                    "expected": f"{title}: {first['name']} {first['expected']}",
                    "actual": f"{first['name']}: {first['actual']}",
                    "reason": f"{first['name']}: expected {first['expected']}, "
                              f"got {first['actual']}",
                }
            for name, path in item.extract.items():
                value = ABSENT if body is ABSENT else read_path(body, path)
                if value is ABSENT or isinstance(value, dict | list):
                    step["status"] = "blocked"
                    return {"status": "blocked", "steps": steps,
                            "reason": f"The answer has no value at {path} to use as {name}"}
                values[name] = str(value)
                if SENSITIVE_KEY.search(name) or SENSITIVE_KEY.search(path):
                    self.scope.hidden.add(str(value))
        if not checked:
            return {"status": "inconclusive", "steps": steps, "reason": "This test checks nothing"}
        return {"status": "passed", "steps": steps}
