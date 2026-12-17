import hashlib
import json
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from bugpilot_core.config import Settings
from bugpilot_core.database import Approval, Run, Store, new_id


def check_repository(repository: str, settings: Settings):
    allowed = {s.strip() for s in settings.github_repositories.split(",") if s.strip()}
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) or repository not in allowed:
        raise ValueError("Repository is not in the operator's GitHub allowlist")


def digest(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def expired(approval: Approval) -> bool:
    deadline = approval.expires_at
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=UTC)
    return deadline <= datetime.now(UTC)


def proposal(store: Store, settings: Settings, run_id: str, finding_id: str, repository: str) -> Approval:
    check_repository(repository, settings)
    with store.session.begin() as session:
        run = session.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if run is None:
            raise KeyError("Run not found")
        existing = session.scalar(select(Approval).where(
            Approval.run_id == run_id, Approval.finding_id == finding_id,
            Approval.repository == repository))
        if existing:
            if existing.status in {"executing", "uncertain", "succeeded"}:
                return existing
            if existing.status in {"proposed", "approved"} and not expired(existing):
                return existing
        finding = next((f for f in run.report.get("findings", []) if f["id"] == finding_id), None)
        if not finding or finding.get("status") != "verified" or len(finding.get("evidence", [])) < 2:
            raise ValueError("Only independently verified findings can be proposed")
        approval_id = existing.id if existing else new_id()
        marker = f"<!-- bugpilot-action:{approval_id} -->"
        body = (f"## Observed UI validation defect\n\n{finding['title']}\n\n"
                f"Expected: {finding['expected']}\n\nObserved: {finding['actual']}\n\n"
                f"Requirement source: {finding['source']}\n\n"
                f"Run: `{run_id}`; finding: `{finding_id}`.\n\n"
                "Independently replayed in a fresh browser context. "
                "Screenshots and the regression test are available in the private BugPilot report.\n\n"
                "This finding concerns observed UI behavior; backend state was not independently checked.\n\n"
                + marker)
        payload = {"repository": repository, "title": f"[BugPilot] {finding['title']}"[:200],
                   "body": body[:8000], "marker": marker}
        item = existing or Approval(id=approval_id, run_id=run_id, finding_id=finding_id,
                                    repository=repository, payload=payload, digest=digest(payload),
                                    status="proposed",
                                    expires_at=datetime.now(UTC) + timedelta(minutes=15))
        item.payload, item.digest, item.status = payload, digest(payload), "proposed"
        item.expires_at = datetime.now(UTC) + timedelta(minutes=15)
        item.result = {}
        if existing is None:
            session.add(item)
        session.flush()
        return item


def decide(store: Store, approval_id: str, expected_digest: str, approve: bool) -> Approval:
    with store.session.begin() as session:
        item = session.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
        if item is None:
            raise KeyError("Approval not found")
        if expected_digest != item.digest or digest(item.payload) != item.digest:
            raise ValueError("Proposal changed; review the current draft")
        if item.status != "proposed" or expired(item):
            raise ValueError("Proposal is expired or has already been decided")
        item.status = "approved" if approve else "rejected"
        return item
