"""Show results in GitHub: annotations, job summary, a check on the commit and one comment."""
import json
import os
from pathlib import Path

import httpx

MARK = "<!-- bugpilot-result -->"
CONCLUSION = {"passed": "success", "failed": "failure", "incomplete": "neutral"}
MAX_TEXT = 60_000


def quiet(text: str) -> str:
    """Titles can contain text from the tested site. It must not notify people or add markup."""
    return (text.replace("<", "&lt;").replace("@", "@​").replace("![", "!​["))


def report(markdown: str, verdict: dict, link: str) -> str:
    answer = {"passed": "BugPilot found nothing that stops this change",
              "failed": "BugPilot found problems",
              "incomplete": "BugPilot could not finish"}[verdict["result"]]
    reasons = "".join(f"- {quiet(reason)}\n" for reason in verdict["reasons"])
    return (f"{MARK}\n### {answer}\n\n{reasons}\n[Open the run]({link})\n\n"
            f"<details><summary>All results</summary>\n\n{quiet(markdown)}\n</details>\n")[:MAX_TEXT]


def annotations(verdict: dict) -> list[str]:
    def escape(text: str) -> str:
        return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    level = "error" if verdict["result"] == "failed" else "warning"
    return [f"::{level} title=BugPilot::{escape(reason)}" for reason in verdict["reasons"]]


def publish(text: str, verdict: dict, link: str, comment: bool) -> list[str]:
    """Returns what could not be done. That never changes the result of the tests."""
    problems = []
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as file:
            file.write(text)
    token, repository = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repository:
        return ["GITHUB_TOKEN or GITHUB_REPOSITORY is not set, so no check was created"]
    event = read_event()
    pull = event.get("pull_request") or {}
    # In a pull request GITHUB_SHA is a temporary merge commit that nobody looks at.
    commit = (pull.get("head") or {}).get("sha") or os.environ.get("GITHUB_SHA")
    with httpx.Client(
        base_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"), timeout=20,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bugpilot-cli"},
    ) as http:
        if commit:
            try:
                http.post(f"/repos/{repository}/check-runs", json={
                    "name": "BugPilot", "head_sha": commit, "status": "completed",
                    "conclusion": CONCLUSION[verdict["result"]], "details_url": link,
                    "output": {"title": "; ".join(verdict["reasons"])[:250] or "Passed",
                               "summary": text}}).raise_for_status()
            except httpx.HTTPError as exc:
                problems.append(f"The check could not be created ({reason(exc)}). "
                                "The job needs the permission checks: write")
        if comment and pull.get("number"):
            try:
                upsert(http, repository, pull["number"], text)
            except httpx.HTTPError as exc:
                problems.append(f"The comment could not be written ({reason(exc)}). "
                                "The job needs the permission pull-requests: write")
    return problems


def upsert(http: httpx.Client, repository: str, number: int, text: str) -> None:
    """One comment for each pull request, updated by every run."""
    path = f"/repos/{repository}/issues/{number}/comments"
    for page in range(1, 11):
        found = http.get(path, params={"per_page": 100, "page": page}).raise_for_status().json()
        for item in found:
            if item["body"].startswith(MARK):
                http.patch(f"/repos/{repository}/issues/comments/{item['id']}",
                           json={"body": text}).raise_for_status()
                return
        if len(found) < 100:
            break
    http.post(path, json={"body": text}).raise_for_status()


def read_event() -> dict:
    try:
        return json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return {}


def reason(exc: httpx.HTTPError) -> str:
    return (str(exc.response.status_code) if isinstance(exc, httpx.HTTPStatusError)
            else type(exc).__name__)
