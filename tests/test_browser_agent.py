import os
import subprocess
import sys

import pytest
from bugpilot_core.agent import run_agent
from bugpilot_core.browser import BrowserRuntime, Meter
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, Decision, RunRequest


class FixturePlanner:
    """Automated-test provider only. Does not demonstrate model autonomy."""

    async def decide(self, observation):
        remaining = observation["remaining_datasets"]
        return Decision(
            dataset_id=remaining[0]["id"] if remaining else None,
            summary="Fixture planner selects the next observed dataset",
            plan=[d["title"] for d in remaining],
        )


@pytest.mark.parametrize("route,expected", [("/broken", 2), ("/fixed", 0)])
async def test_real_browser_independent_reproduction_and_regression(
    fixture_server, tmp_path, route, expected
):
    settings = Settings(
        trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path
    )
    request = RunRequest(
        project_id="test",
        objective="Test declared form constraints",
        authorize_synthetic_submissions=True,
        budget=Budget(max_tools=160, max_scenarios=10),
    )
    events = []
    result = await run_agent(
        "integration",
        fixture_server + route,
        request,
        settings,
        lambda kind, payload: events.append((kind, payload)),
        planner=FixturePlanner(),
    )
    assert result["status"] == "completed", (result["error"], events)
    assert len(result["findings"]) == expected
    assert result["provider"] == "test-fixture"
    assert result["model_calls"] == 0
    assert result["tools"] <= 160
    assert len(result["completed"]) == len(set(result["completed"]))
    for finding in result["findings"]:
        assert finding["status"] == "verified"
        assert len(finding["evidence"]) == 2
        for evidence in finding["evidence"]:
            assert (tmp_path / "integration" / evidence["screenshot"]).is_file()
        script = tmp_path / "integration" / finding["regression_file"]
        broken = subprocess.run(
            [sys.executable, str(script)], capture_output=True, timeout=30, env=os.environ.copy()
        )
        assert broken.returncode == 1
        assert b"AssertionError" in broken.stderr
        fixed = script.with_name("fixed_" + script.name)
        fixed.write_text(script.read_text().replace("/broken", "/fixed"))
        fixed_result = subprocess.run(
            [sys.executable, str(fixed)], capture_output=True, timeout=30, env=os.environ.copy()
        )
        assert fixed_result.returncode == 0, fixed_result.stderr.decode()


async def test_budget_returns_partial_results(fixture_server, tmp_path):
    result = await run_agent(
        "budget",
        fixture_server,
        RunRequest(
            project_id="x",
            objective="Test the form",
            authorize_synthetic_submissions=True,
            budget=Budget(max_tools=3),
        ),
        Settings(trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path),
        lambda *_: None,
        planner=FixturePlanner(),
    )
    assert result["status"] == "budget_exhausted"
    assert result["tools"] == 3
    assert result["datasets"]


async def test_repeated_or_invented_action_stops(fixture_server, tmp_path):
    class InvalidPlanner:
        async def decide(self, observation):
            return Decision(dataset_id="invented", summary="Invalid fixture")

    result = await run_agent(
        "invalid",
        fixture_server,
        RunRequest(project_id="x", objective="Test the form", authorize_synthetic_submissions=True),
        Settings(trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path),
        lambda *_: None,
        planner=InvalidPlanner(),
    )
    assert result["completed"] == []
    assert result["stop"] == "Invalid or repeated planner action"


async def test_subresources_and_websockets_are_blocked(fixture_server, tmp_path):
    settings = Settings(trusted_local_mode=True, allowed_origins=fixture_server)
    async with BrowserRuntime(settings, fixture_server, Meter(Budget()), tmp_path) as runtime:
        assert runtime.page
        result = await runtime.page.evaluate("""async () => {
          try { await fetch('http://127.0.0.1:9/private'); return 'leaked'; }
          catch { return 'blocked'; }
        }""")
        assert result == "blocked"


async def test_no_permission_never_fills(fixture_server, tmp_path):
    result = await run_agent(
        "denied",
        fixture_server,
        RunRequest(project_id="x", objective="Inspect the form"),
        Settings(trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path),
        lambda *_: None,
        planner=FixturePlanner(),
    )
    assert result["outcomes"] == []
    # Pages are still discovered and checked, but nothing is filled in or sent.
    assert result["status"] == "completed_read_only"
    assert result["scenario_results"] == []
    assert not {"fill", "submit"} & set(result["tool_breakdown"])
