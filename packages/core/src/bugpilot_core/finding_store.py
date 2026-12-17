"""The history of each defect: where it was seen, how it was verified, when it was fixed."""
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from bugpilot_core.cases import SPEC, AnySpec, FormSpec, PageSpec, spec_risk
from bugpilot_core.contracts import ALL_AUDITS
from bugpilot_core.database import Case, CaseVersion, FindingEvent, FindingRecord, Run, Store, now
from bugpilot_core.environments import relative, without_origin

FindingStatus = Literal[
    "suspected", "verified", "intermittent", "inconclusive", "not_reproduced", "false_positive",
    "resolved", "reopened", "ignored",
]
Stage = Literal["open", "assigned", "in_progress", "fix_submitted", "verification_pending", "closed"]
# A person decided these. A new sighting is recorded but does not change the decision.
DECIDED = {"false_positive", "ignored"}
OPEN = {"suspected", "verified", "intermittent", "inconclusive", "reopened"}
HEURISTIC = {"semantic_password_confirmation_pair", "semantic_field_type", "semantic_date_order",
             "saved_record_is_kept", "search_heuristic"}
# These checks name the affected element. The others are judged for the page as a whole.
TARGETED_CHECKS = {"runtime", "links", "controls"}


def reported_status(finding: dict) -> FindingStatus:
    """Translate what one run measured into the status of the defect."""
    status = finding.get("status")
    if status in {"verified", "intermittent"}:
        return status
    if status == "unverified" and finding.get("verification", {}).get("attempts"):
        return "not_reproduced"
    return "suspected"


def note(
    session: Session, record: FindingRecord, status: str, actor: str, text: str = "",
    run_id: str | None = None, kind: Literal["status", "work", "comment"] = "status",
) -> None:
    session.add(FindingEvent(finding_id=record.id, run_id=run_id, actor=actor, status=status,
                             kind=kind, note=text[:4000 if kind == "comment" else 500]))


def stage_of(record: FindingRecord, checking: bool) -> Stage:
    """How far the work is. `checking` says that the run that checks the fix has not ended."""
    if record.status not in OPEN | {"not_reproduced"}:
        return "closed"
    if checking:
        return "verification_pending"
    if record.stage == "in_progress":
        return "in_progress"
    if record.stage == "fix_submitted":
        return "fix_submitted"
    return "assigned" if record.assignee else "open"


def work_on(
    session: Session, record: FindingRecord, actor: str, stage: str | None, assignee: str | None,
) -> None:
    """Who works on it and how far they are. This never changes what BugPilot measured."""
    if assignee is not None and assignee != record.assignee:
        record.assignee = assignee
        note(session, record, record.status, actor,
             f"Assigned to {assignee}" if assignee else "Assigned to nobody", kind="work")
    if stage is not None and stage != record.stage:
        record.stage = stage
        note(session, record, record.status, actor,
             {"open": "Work stopped", "in_progress": "Work started",
              "fix_submitted": "Fix submitted. It counts as fixed when its test passes"}[stage],
             kind="work")


def observe(
    session: Session, project_id: str, run_id: str, finding: dict, basis: str = "deterministic",
) -> FindingRecord:
    """Add a defect, or another sighting of a known one."""
    seen = reported_status(finding)
    # The run whose files the evidence names. Later runs may see the defect without new evidence.
    finding = {**finding, "run_id": run_id}
    record = session.scalar(select(FindingRecord).where(
        FindingRecord.project_id == project_id, FindingRecord.fingerprint == finding["id"],
    ).with_for_update())
    if record is None:
        record = FindingRecord(
            project_id=project_id, fingerprint=finding["id"], title=finding["title"][:300],
            category=finding.get("category", "functional"), severity=finding["severity"],
            status=seen, basis=basis, first_run_id=run_id, last_run_id=run_id, occurrences=1,
            data=finding,
        )
        session.add(record)
        session.flush()
        note(session, record, seen, "bugpilot", "First seen", run_id)
        return record
    if record.last_run_id == run_id and record.status == seen:
        record.data = finding
        return record
    if record.last_run_id != run_id:  # A run reports a defect once, however often it stores it.
        record.occurrences += 1
    record.last_seen, record.last_run_id = now(), run_id
    if record.status in DECIDED:
        return record
    # An unconfirmed sighting says less than an earlier confirmed one.
    if seen in {"verified", "intermittent"} or record.status not in {"verified", "reopened"}:
        record.data = finding
    previous = record.status
    if previous == "resolved":
        if seen in {"verified", "intermittent"}:
            record.status, record.stage = "reopened", "open"
    elif seen == "verified" and previous != "reopened":
        record.status = "verified"
    elif previous not in {"verified", "reopened"}:
        record.status = seen
    if record.status != previous:
        note(session, record, record.status, "bugpilot", "Seen again", run_id)
    return record


def record_report(session: Session, run: Run, report: dict) -> None:
    """Store the findings of a finished workflow or of a whole run."""
    for finding in report.get("findings") or []:
        basis = "heuristic" if finding.get("expectation_source") in HEURISTIC else "deterministic"
        observe(session, run.project_id, run.id, finding, basis)


def backfill(store: Store) -> int:
    """Give findings of runs made before this table existed their own record. Safe to repeat."""
    with store.session.begin() as session:
        if session.scalar(select(FindingRecord.id).limit(1)):
            return 0
        count = 0
        for run in session.scalars(select(Run).order_by(Run.created_at)):
            record_report(session, run, run.report or {})
            count += len((run.report or {}).get("findings") or [])
        return count


def set_status(
    session: Session, record: FindingRecord, status: str, actor: str, text: str = "",
    run_id: str | None = None,
) -> None:
    if record.status == status and not text:
        return
    if status in {"resolved", "reopened"}:
        record.stage = "open"
    record.status = status
    note(session, record, status, actor, text, run_id)


class NotRepeatable(ValueError):
    pass


def spec_for(finding: dict) -> AnySpec:
    """The saved test that fails while this defect exists and passes once it is fixed."""
    if finding.get("regression_spec"):
        return SPEC.validate_python(finding["regression_spec"])
    path = relative(finding.get("page_url") or "/")
    if finding.get("regression_steps"):
        return FormSpec(
            path=path, form_index=finding.get("regression_form_index", 0),
            steps=finding["regression_steps"], requirement=finding["source"][:500],
        )
    evidence = next(iter(finding.get("evidence") or []), {})
    if "rule" in evidence and evidence.get("check") in ALL_AUDITS:
        return PageSpec(
            path=path, viewport=evidence.get("viewport") or "desktop", check=evidence["check"],
            rule=evidence["rule"],
            target=without_origin(evidence.get("target", ""))[:400]
            if evidence["check"] in TARGETED_CHECKS else "",
        )
    raise NotRepeatable(
        "This finding has no recorded steps to repeat. Run the scan again, then save the new result"
    )


def case_for(session: Session, record: FindingRecord, actor: str) -> Case:
    """The saved test of a finding, made on first use."""
    existing = session.scalar(select(Case).where(Case.finding_id == record.id)
                              .order_by(Case.created_at).limit(1))
    if existing:
        return existing
    spec = spec_for(record.data)
    return create_case(
        session, record.project_id, actor, spec, title=f"Fixed: {record.title}"[:200],
        description=f"Expected: {record.data.get('expected', '')}"[:2000],
        feature=record.category, priority="high" if record.severity in {"critical", "high"}
        else "medium", origin="finding", finding_id=record.id, tags=["regression"],
    )


def create_case(
    session: Session, project_id: str, actor: str, spec: AnySpec, *, risk: str | None = None,
    note: str = "Created", **values,
) -> Case:
    case = Case(
        project_id=project_id, kind=spec.kind, risk=risk or spec_risk(spec),
        spec=spec.model_dump(mode="json"), **{"status": "approved", **values},
    )
    session.add(case)
    session.flush()
    session.add(CaseVersion(case_id=case.id, version=1, spec=case.spec, note=note, actor=actor))
    return case
