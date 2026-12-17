"""Opt-in real PostgreSQL + Redis + Celery test; planner is explicitly a test fixture."""

import asyncio
import os
import sys
import time
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from bugpilot_api import main as api
from bugpilot_core.agent import run_agent
from bugpilot_core.config import Settings
from bugpilot_core.contracts import Decision
from bugpilot_core.database import Run, Store
from bugpilot_worker import main as worker
from celery.contrib.testing.worker import start_worker
from fastapi.testclient import TestClient
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

pytestmark = [
    pytest.mark.skipif(
        not os.getenv("BUGPILOT_TEST_DATABASE_URL"),
        reason="Set BUGPILOT_TEST_DATABASE_URL for real service tests",
    ),
    # Async psycopg needs a selector loop, while Playwright needs the proactor loop on Windows.
    pytest.mark.skipif(sys.platform == "win32", reason="The worker only runs on Linux"),
]


class FixturePlanner:
    async def decide(self, observation):
        return Decision(
            dataset_id=observation["remaining_datasets"][0]["id"],
            summary="Integration-test fixture provider",
        )


def test_real_queue_worker_checkpoints_and_sse(fixture_server, tmp_path, monkeypatch):
    database_url = os.environ["BUGPILOT_TEST_DATABASE_URL"]
    redis_url = os.getenv("BUGPILOT_TEST_REDIS_URL", "redis://localhost:6379/15")
    monkeypatch.setenv("DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    settings = Settings(
        database_url=database_url,
        redis_url=redis_url,
        api_token="t" * 40,
        gemini_api_key="test-fixture-only",
        allow_model_calls=True,
        gemini_max_token_rate="3",
        trusted_local_mode=True,
        allowed_origins=fixture_server,
        artifact_dir=tmp_path,
    )
    store = Store(database_url)
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://")

    async def setup():
        async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
            await saver.setup()

    asyncio.run(setup())

    async def fixture_agent(*args, **kwargs):
        return await run_agent(*args, **kwargs, planner=FixturePlanner())

    monkeypatch.setattr(worker, "settings", settings)
    monkeypatch.setattr(worker, "run_agent", fixture_agent)
    monkeypatch.setattr(api, "settings", settings)
    monkeypatch.setattr(api, "store", store)
    monkeypatch.setattr(api, "queue", worker.app)
    queue_name = f"bugpilot-it-{uuid4().hex}"
    worker.app.conf.update(broker_url=redis_url, task_default_queue=queue_name)
    try:
        with start_worker(
            worker.app,
            pool="solo",
            concurrency=1,
            perform_ping_check=False,
            queues=[queue_name],
            shutdown_timeout=30,
        ):
            with TestClient(api.app) as client:
                client.headers["Authorization"] = "Bearer " + settings.api_token
                project = client.post(
                    "/projects", json={"name": "Service integration", "url": fixture_server}
                ).json()
                response = client.post(
                    "/runs",
                    json={
                        "project_id": project["id"],
                        "objective": "Test form constraints",
                        "authorize_synthetic_submissions": True,
                    },
                )
                assert response.status_code == 201, response.text
                run_id = response.json()["id"]
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    result = client.get(f"/runs/{run_id}").json()
                    if result["status"] not in {"queued", "running"}:
                        break
                    time.sleep(0.2)
                assert result["status"] == "completed", result
                assert len(result["report"]["findings"]) == 2
                assert result["report"]["provider"] == "test-fixture"
                assert '"kind": "finding"' in client.get(f"/runs/{run_id}/events").text

                # Send the same task again through Redis; it must not repeat browser work.
                before = len(store.events(run_id))
                worker.app.send_task("bugpilot.execute", args=[run_id, 0])
                time.sleep(1)
                assert len(store.events(run_id)) == before

                async def durable_checkpoint():
                    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
                        checkpoint = await saver.aget_tuple({"configurable": {"thread_id": run_id}})
                        assert checkpoint is not None
                        assert len(checkpoint.checkpoint["channel_values"]["completed"]) == 7

                asyncio.run(durable_checkpoint())
                with store.session() as session:
                    assert session.get(Run, run_id).lease_owner is None
    finally:
        store.engine.dispose()
