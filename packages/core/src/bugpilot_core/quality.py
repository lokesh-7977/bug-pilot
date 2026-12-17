"""Decide whether a run is good enough to release. Used by CI, the CLI and notifications."""
from typing import Literal

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import Case, Execution, FindingRecord, Run

Level = Literal["critical", "high", "medium", "low", "informational", "none"]
LEVELS: list[str] = ["informational", "low", "medium", "high", "critical"]
FINISHED = {"completed", "completed_read_only"}


class Rules(StrictModel):
    # Verified findings of this severity or worse fail the gate. "none" ignores findings.
    fail_on: Level = "high"
    max_failed: int = Field(default=0, ge=0, le=10_000)
    # A blocked or inconclusive test proves nothing, so by default it does not pass the gate.
    allow_blocked: bool = False
    allow_flaky: bool = True


class Verdict(StrictModel):
    # incomplete: the run did not finish, so there is no answer about the product.
    result: Literal["passed", "failed", "incomplete"]
    reasons: list[str]
    rules: Rules


def judge(session: Session, run: Run, rules: Rules) -> Verdict:
    if run.status not in FINISHED:
        return Verdict(result="incomplete", rules=rules, reasons=[
            f"The run ended as {run.status.replace('_', ' ')}"])
    reasons: list[str] = []
    rows = session.execute(select(Execution.status, Execution.flaky, Case.title).join(
        Case, Case.id == Execution.case_id).where(Execution.run_id == run.id)).all()

    def names(wanted: list[str]) -> str:
        return ", ".join(wanted[:5]) + (f" and {len(wanted) - 5} more" if len(wanted) > 5 else "")

    failed = [title for status, _, title in rows if status == "failed"]
    if len(failed) > rules.max_failed:
        reasons.append(f"{len(failed)} failed: {names(failed)}")
    flaky = [title for _, flaky, title in rows if flaky]
    if flaky and not rules.allow_flaky:
        reasons.append(f"{len(flaky)} unstable: {names(flaky)}")
    unclear = [title for status, shaky, title in rows
               if status in {"blocked", "inconclusive", "skipped"} and not shaky]
    if unclear and not rules.allow_blocked:
        reasons.append(f"{len(unclear)} gave no answer: {names(unclear)}")

    if rules.fail_on != "none":
        reported = [f for f in run.report.get("findings") or [] if f.get("status") == "verified"]
        decided = {record.fingerprint: record for record in session.scalars(
            select(FindingRecord).where(
                FindingRecord.project_id == run.project_id,
                FindingRecord.fingerprint.in_([f["id"] for f in reported])))}
        serious = []
        for finding in reported:
            record = decided.get(finding["id"])
            if record and record.status in {"false_positive", "ignored"}:
                continue
            severity = record.severity if record else finding["severity"]
            if LEVELS.index(severity) >= LEVELS.index(rules.fail_on):
                serious.append(f"{finding['title']} ({severity})")
        if serious:
            reasons.append(f"{len(serious)} verified findings: {names(serious)}")
    return Verdict(result="failed" if reasons else "passed", reasons=reasons, rules=rules)
