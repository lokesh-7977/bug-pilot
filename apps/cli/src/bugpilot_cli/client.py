"""The BugPilot API, as the command line and the MCP server use it."""
import os
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

ENDED = {"completed", "completed_read_only", "failed", "cancelled", "interrupted",
         "budget_exhausted", "flow_unfinished"}
ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f-]{27}$")


class Problem(Exception):
    """Something the person has to change. The text says what."""


class Unavailable(Problem):
    """BugPilot did not answer, so nothing is known about the product."""


class Client:
    def __init__(self, url: str | None = None, token: str | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.url = (url or os.environ.get("BUGPILOT_URL") or "http://localhost:8000").rstrip("/")
        # Only from the environment: arguments stay in the shell history and in process lists.
        token = token or os.environ.get("BUGPILOT_TOKEN", "")
        if not token:
            raise Problem("Set BUGPILOT_TOKEN to an access token, which you make in the dashboard under Settings")
        self.http = httpx.Client(
            base_url=self.url, timeout=60, transport=transport,
            headers={"Authorization": f"Bearer {token}", "User-Agent": "bugpilot-cli"})

    def call(self, method: str, path: str, **options: Any) -> Any:
        try:
            response = self.http.request(method, path, **options)
        except httpx.HTTPError as exc:
            raise Unavailable(
                f"BugPilot does not answer at {self.url} ({type(exc).__name__})") from exc
        if response.status_code == 401:
            raise Problem("BugPilot refused the access token")
        if response.status_code >= 500:
            raise Unavailable(f"BugPilot failed to handle this request ({response.status_code})")
        if response.status_code >= 400:
            raise Problem(explain(response))
        if "json" in response.headers.get("content-type", ""):
            return response.json()
        return response.text

    def get(self, path: str, **query: Any) -> Any:
        return self.call("GET", path, params={k: v for k, v in query.items() if v is not None})

    def post(self, path: str, body: dict | None = None) -> Any:
        return self.call("POST", path, json=body if body is not None else {})

    def patch(self, path: str, body: dict) -> Any:
        return self.call("PATCH", path, json=body)

    # Names are easier to write in a CI file than ids, so both work.
    def project(self, wanted: str) -> dict:
        return pick(self.get("/projects"), wanted, "project", ("name", "url"))

    def suite(self, project_id: str, wanted: str) -> dict:
        return pick(self.get(f"/projects/{project_id}/suites"), wanted, "suite")

    def environment(self, project_id: str, wanted: str) -> dict:
        return pick(self.get(f"/projects/{project_id}/environments"), wanted, "environment")

    def wait(
        self, run_id: str, seconds: float, tell: Callable[[dict], None] = lambda _: None,
        every: float = 2,
    ) -> dict:
        """Return the summary of the ended run. Short outages do not end the wait."""
        until, silent = time.monotonic() + seconds, 0
        while True:
            try:
                summary = self.get(f"/runs/{run_id}/summary")
                silent = 0
            except Unavailable:
                silent += 1
                if silent >= 10:
                    raise
            else:
                tell(summary)
                if summary["status"] in ENDED:
                    return summary
            if time.monotonic() >= until:
                raise TimeoutError
            time.sleep(every)


def pick(items: list[dict], wanted: str, kind: str, keys: tuple[str, ...] = ("name",)) -> dict:
    for item in items:
        if item["id"] == wanted:
            return item
    found = [item for item in items
             if any(str(item[key]).rstrip("/").casefold() == wanted.rstrip("/").casefold()
                    for key in keys)]
    if len(found) == 1:
        return found[0]
    if found:
        raise Problem(f"More than one {kind} is called {wanted}. Use its id")
    names = ", ".join(sorted(str(item["name"]) for item in items)[:20]) or "none yet"
    raise Problem(f"There is no {kind} called {wanted}. Known: {names}")


def explain(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        return ". ".join(
            f"{' '.join(str(part) for part in item.get('loc', []) if part != 'body')}: "
            f"{item.get('msg')}" for item in detail)
    return f"BugPilot refused this request ({response.status_code})"
