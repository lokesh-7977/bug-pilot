from bugpilot_core.agent import run_agent
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Budget, Decision, RunRequest
from langgraph.checkpoint.memory import InMemorySaver


class Planner:
    async def decide(self, observation):
        return Decision(dataset_id=observation["remaining_datasets"][0]["id"], summary="Fixture")


async def test_pause_resume_uses_checkpoint_without_replaying_completed_scenario(
    fixture_server, tmp_path
):
    saver = InMemorySaver()
    settings = Settings(
        trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path
    )
    request = RunRequest(
        project_id="test",
        objective="Test form constraints",
        authorize_synthetic_submissions=True,
        budget=Budget(max_tools=100),
    )
    observations = []

    def emit(kind, payload):
        if kind == "observation":
            observations.append(payload["dataset_id"])

    paused = await run_agent(
        "pause",
        fixture_server + "/fixed",
        request,
        settings,
        emit,
        planner=Planner(),
        checkpointer=saver,
        control=lambda: "pause_requested" if observations else "running",
    )
    assert paused["status"] == "paused", paused
    assert len(observations) == 1
    resumed = await run_agent(
        "pause",
        fixture_server + "/fixed",
        request,
        settings,
        emit,
        planner=Planner(),
        checkpointer=saver,
        resume_report=paused,
    )
    assert resumed["status"] == "completed", resumed
    executed = [item["dataset_id"] for item in resumed["scenario_results"]]
    assert executed == observations
    assert len(set(observations)) == len(observations) == 7
    assert resumed["tools"] > paused["tools"]
    assert resumed["elapsed_seconds"] >= paused["elapsed_seconds"]


async def test_verification_budget_retains_unverified_candidate(fixture_server, tmp_path):
    class NegativePlanner:
        async def decide(self, observation):
            target = next(d for d in observation["remaining_datasets"] if d["id"].endswith("email"))
            return Decision(dataset_id=target["id"], summary="Fixture")

    result = await run_agent(
        "candidate",
        fixture_server,
        RunRequest(
            project_id="x",
            objective="Test email",
            authorize_synthetic_submissions=True,
            budget=Budget(max_tools=12),
        ),
        Settings(trusted_local_mode=True, allowed_origins=fixture_server, artifact_dir=tmp_path),
        lambda *_: None,
        planner=NegativePlanner(),
    )
    assert result["status"] == "budget_exhausted"
    assert len(result["findings"]) == 1
    assert result["findings"][0]["status"] == "unverified"
