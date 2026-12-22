"""Run metrics computed from stored reports. Missing measurements are null, never estimated."""
import math

from sqlalchemy import func, select
from sqlalchemy.orm import undefer

from bugpilot_core.access import visible
from bugpilot_core.database import Event, Project, Run, Store

MAX_RUNS = 500


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _percentile(values: list[float], percent: int) -> float | None:
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(len(values) * percent / 100) - 1)]


def summarize(store: Store, user_id: str | None = None) -> dict:
    """Pass user_id to restrict to the projects of one person; None covers every project."""
    with store.session() as session:
        query = select(Run).options(undefer(Run.report)).order_by(
            Run.created_at.desc()).limit(MAX_RUNS)
        events = select(Event.kind, func.count()).where(
            Event.kind.in_(["tool_failed", "tool_rejected"])
        ).group_by(Event.kind)
        if user_id is not None:
            query = query.join(Project).where(visible(user_id))
            events = events.join(Run, Event.run_id == Run.id).join(Project).where(
                visible(user_id)
            )
        runs = session.scalars(query).all()
        counts = {kind: count for kind, count in session.execute(events)}
    statuses: dict[str, int] = {}
    for run in runs:
        statuses[run.status] = statuses.get(run.status, 0) + 1
    reports = [run.report for run in runs if "elapsed_seconds" in run.report]
    findings = [item for report in reports for item in report.get("findings", [])]
    checked = [item for item in findings if item.get("verification", {}).get("attempts")]
    verified = [item for item in findings if item.get("status") == "verified"]
    planned = [report for report in reports if report.get("model_calls")]
    durations = [float(report["elapsed_seconds"]) for report in reports]
    cost = sum(float(report.get("estimated_cost_usd", 0)) for report in reports)
    severities: dict[str, int] = {}
    for item in verified:
        severities[item["severity"]] = severities.get(item["severity"], 0) + 1
    return {
        "runs_total": len(runs),
        "runs_by_status": statuses,
        "runs_measured": len(reports),
        "verified_findings": len(verified),
        "verified_findings_by_severity": severities,
        "verification_success_rate": round(len(verified) / len(checked), 4) if checked else None,
        "browser_tool_calls": sum(report.get("tools", 0) for report in reports),
        "failed_tool_events": counts.get("tool_failed", 0),
        "rejected_planner_actions": counts.get("tool_rejected", 0),
        "repeated_actions_prevented": sum(
            report.get("reliability", {}).get("repeated_actions_prevented", 0)
            for report in reports
        ),
        "runs_using_a_model": len(planned),
        "average_model_calls": _mean([report["model_calls"] for report in planned]),
        "average_tokens": _mean([report.get("tokens", 0) for report in planned]),
        "estimated_cost_per_model_run_usd": _mean(
            [float(report.get("estimated_cost_usd", 0)) for report in planned]
        ),
        "estimated_cost_per_verified_finding_usd": (
            round(cost / len(verified), 6) if planned and verified else None
        ),
        "average_duration_seconds": _mean(durations),
        "p50_duration_seconds": _percentile(durations, 50),
        "p95_duration_seconds": _percentile(durations, 95),
        "scope": f"Most recent {MAX_RUNS} runs. Costs are upper estimates, not billed amounts.",
    }
