"""Approved GitHub issue creation. Ambiguous writes require read-only reconciliation."""
import httpx
from sqlalchemy import select

from bugpilot_core.approvals import check_repository, digest, expired
from bugpilot_core.config import Settings
from bugpilot_core.database import Approval, Store


async def execute_issue(store: Store, settings: Settings, approval_id: str,
                        transport: httpx.AsyncBaseTransport | None = None, reconcile: bool = False) -> dict:
    if not settings.github_token:
        raise ValueError("Configure a server-side GitHub token before external actions")
    with store.session.begin() as session:
        item = session.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
        if not item:
            raise KeyError("Approval not found")
        check_repository(item.repository, settings)
        if digest(item.payload) != item.digest:
            raise ValueError("Approval payload integrity check failed")
        if item.status == "succeeded":
            return {"status": item.status, **item.result}
        if reconcile:
            if item.status not in {"executing", "uncertain"}:
                raise ValueError("Only ambiguous or interrupted actions can be reconciled")
        elif item.status == "executing":
            raise ValueError("Issue creation is already in progress; reconcile before retrying")
        elif item.status != "approved" or expired(item):
            raise ValueError("A current approved proposal is required")
        else:
            item.status = "executing"
        payload = dict(item.payload)

    result: dict = {}
    status = "uncertain"
    headers = {"Authorization": f"Bearer {settings.github_token}",
               "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    async with httpx.AsyncClient(base_url="https://api.github.com", headers=headers,
                                 timeout=15, follow_redirects=False, transport=transport) as client:
        try:
            # Reconciliation never POSTs, even when no marker is found in the bounded search.
            if reconcile:
                for page in range(1, 11):
                    response = await client.get(f"/repos/{payload['repository']}/issues",
                        params={"state": "all", "per_page": 100, "page": page})
                    response.raise_for_status()
                    issues = response.json()
                    match = next((i for i in issues if payload["marker"] in (i.get("body") or "")), None)
                    if match:
                        result = {"url": match["html_url"], "number": match["number"]}
                        status = "succeeded"
                        break
                    if len(issues) < 100:
                        break
            else:
                response = await client.post(f"/repos/{payload['repository']}/issues",
                    json={"title": payload["title"], "body": payload["body"]})
                response.raise_for_status()
                data = response.json()
                result = {"url": data["html_url"], "number": data["number"]}
                status = "succeeded"
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            result = {"error": type(exc).__name__, "message": "No automatic retry; reconcile before further action"}
    with store.session.begin() as session:
        item = session.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
        assert item
        if item.status != "succeeded":
            item.status, item.result = status, result
        return {"status": item.status, **item.result}
