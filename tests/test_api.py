from threading import Timer

from bugpilot_api import main
from bugpilot_core.config import Settings
from bugpilot_core.database import Base, Dispatch, Run, Store
from conftest import add_operator
from fastapi.testclient import TestClient
from sqlalchemy import select


def test_auth_project_persistence_and_safe_cancellation(tmp_path, database_url, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    add_operator(store)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(
        main,
        "settings",
        Settings(
            trusted_local_mode=True,
            allowed_origins="http://localhost:3001",
            ai_model="test-model",
            ai_api_key="test-placeholder",
            allow_model_calls=True,
            ai_max_token_rate="3",
        ),
    )
    queued = []
    monkeypatch.setattr(main.queue, "send_task", lambda *a, **kw: queued.append((a, kw)))
    with TestClient(main.app) as client:
        assert client.get("/projects").status_code == 401
        client.headers["Authorization"] = "Bearer " + "x" * 32
        project = client.post("/projects", json={"name": "Demo", "url": "http://localhost:3001"})
        assert project.status_code == 201
        too_expensive = client.post(
            "/runs",
            json={
                "project_id": project.json()["id"],
                "objective": "Inspect registration",
                "authorize_synthetic_submissions": True,
                "budget": {"max_cost_usd": 5},
            },
        )
        assert too_expensive.status_code == 422
        run = client.post(
            "/runs",
            json={
                "project_id": project.json()["id"],
                "objective": "Inspect registration",
                "authorize_synthetic_submissions": True,
            },
        )
        assert run.status_code == 201
        run_id = run.json()["id"]
        with store.session() as session:
            assert session.scalar(select(Dispatch)).generation == 0
        # The newest picture of the browser, until the run ends.
        folder = tmp_path / run_id
        folder.mkdir()
        (folder / "live.jpg").write_bytes(b"picture")
        (folder / "live.json").write_text('[{"number": 1, "kind": "click"}]', encoding="utf-8")
        monkeypatch.setattr(main.settings, "artifact_dir", tmp_path)
        ending = Timer(1, lambda: client.post(f"/runs/{run_id}/cancel"))
        ending.start()
        pictures = client.get(f"/runs/{run_id}/live").text
        ending.join()
        assert pictures.count("data: ") == 1 and '"image": "cGljdHVyZQ=="' in pictures
        assert '"hands": [{"number": 1, "kind": "click"}]' in pictures
        assert (folder / "live.watched").is_file()  # So the browser knows that somebody looks.
        assert len(queued) == 1
        assert client.post(f"/runs/{run_id}/cancel").json()["status"] == "cancelled"
        store.event(run_id, "observation", {"message": "test"})
        cursor = store.events(run_id)[-1]["id"]
        store.event(run_id, "completed", {"status": "cancelled"})
        stream = client.get(f"/runs/{run_id}/events", headers={"Last-Event-ID": str(cursor)})
        assert '"kind": "completed"' in stream.text
        assert '"kind": "observation"' not in stream.text
    with store.session() as session:
        assert session.get(Run, run_id).status == "cancelled"
