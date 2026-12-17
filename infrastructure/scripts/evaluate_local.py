"""Explicit fixture-provider evaluation against the real local Next.js demo.

This measures execution mechanics, NOT model autonomy. No provider API is called.
"""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

from bugpilot_core.agent import run_agent
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Decision, RunRequest


class FixturePlanner:
    async def decide(self, observation: dict) -> Decision:
        remaining = observation["remaining_datasets"]
        return Decision(
            dataset_id=remaining[0]["id"] if remaining else None,
            summary="TEST FIXTURE: select next available dataset",
            plan=[d["title"] for d in remaining],
        )


async def main():
    root = Path("artifacts")
    run_id = "local-fixture-evaluation"
    settings = Settings(
        trusted_local_mode=True, allowed_origins="http://localhost:3001", artifact_dir=root
    )
    events = []
    report = await run_agent(
        run_id,
        "http://localhost:3001",
        RunRequest(
            project_id="evaluation",
            objective="Test observed form validation constraints",
            authorize_synthetic_submissions=True,
        ),
        settings,
        lambda kind, payload: events.append({"kind": kind, "payload": payload}),
        planner=FixturePlanner(),
    )
    regressions = []
    for finding in report["findings"]:
        if finding["regression_file"]:
            completed = subprocess.run(
                [sys.executable, str(root / run_id / finding["regression_file"])],
                capture_output=True,
                timeout=30,
            )
            regressions.append(
                {
                    "finding_id": finding["id"],
                    "exit_code": completed.returncode,
                    "expected_failure": b"AssertionError" in completed.stderr,
                }
            )
    report["regression_validation"] = regressions
    (root / run_id / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (root / run_id / "events.json").write_text(json.dumps(events, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                k: report[k]
                for k in (
                    "status",
                    "provider",
                    "tools",
                    "model_calls",
                    "tokens",
                    "elapsed_seconds",
                    "regression_validation",
                )
            }
        )
    )
    print(f"Verified findings: {len(report['findings'])}; report: {root / run_id / 'report.json'}")
    if (
        report["status"] != "completed"
        or not regressions
        or not all(r["exit_code"] == 1 and r["expected_failure"] for r in regressions)
    ):
        raise SystemExit(1)


asyncio.run(main())
