"""The recording of a reproduced defect: made by the browser, kept in the database, and shown only to
people who may see the run."""
import pytest
from bugpilot_api import main
from bugpilot_core import recordings
from bugpilot_core.config import Settings
from bugpilot_core.database import Base, Event, Project, Recording, Run, Store
from bugpilot_core.deletion import delete_project
from bugpilot_core.retention import purge_artifacts
from conftest import add_operator
from fastapi.testclient import TestClient
from sqlalchemy import select

VIDEO = bytes(range(256)) * 40


@pytest.fixture
def bench(database_url, tmp_path, monkeypatch):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    with store.session.begin() as session:
        session.add(Project(id="p", name="Shop", url="http://shop.test"))
        session.flush()
        session.add(Run(id="r", project_id="p", status="completed", request={"objective": "Look"}))
        session.flush()
        session.add(Event(run_id="r", kind="completed", payload={}))
    folder = tmp_path / "artifacts" / "r"
    folder.mkdir(parents=True)
    (folder / "defect.webm").write_bytes(VIDEO)
    settings = Settings(artifact_dir=tmp_path / "artifacts", trusted_local_mode=True,
                        session_state_dir=tmp_path / "sessions", database_url=database_url)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "settings", settings)
    yield store, settings, folder
    store.engine.dispose()


def test_a_recording_moves_into_the_database_and_is_served_in_parts(bench):
    store, _, folder = bench
    token = add_operator(store)
    with TestClient(main.app, headers={"Authorization": f"Bearer {token}"}) as client:
        path = "/runs/r/artifacts/defect.webm"
        assert client.get(path).content == VIDEO
        assert recordings.keep(store, "r", folder) == 1 and not list(folder.iterdir())
        whole = client.get(path)
        assert (whole.status_code, whole.content, whole.headers["content-type"]) == (
            200, VIDEO, "video/webm")
        part = client.get(path, headers={"Range": "bytes=300-399"})
        assert (part.status_code, part.content) == (206, VIDEO[300:400])
        assert part.headers["content-range"] == f"bytes 300-399/{len(VIDEO)}"
        assert client.get(path, headers={"Range": "bytes=-5"}).content == VIDEO[-5:]
        assert client.get(path, headers={"Range": f"bytes={len(VIDEO)}-"}).status_code == 416
        assert client.get("/runs/r/artifacts/other.webm").status_code == 404
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_recordings_go_with_their_run(bench):
    store, settings, folder = bench
    recordings.keep(store, "r", folder)
    assert recordings.sizes(store) == {"r": len(VIDEO)}
    # The space in the database counts too. Nothing else is left in the folder of this run.
    with store.session.begin() as session:
        session.scalars(select(Recording)).one().size = 2_000_000
    assert purge_artifacts(store, settings.model_copy(update={"artifact_quota_mb": 1})) == ["r"]
    assert recordings.sizes(store) == {}
    folder.mkdir()
    (folder / "again.webm").write_bytes(VIDEO)
    recordings.keep(store, "r", folder)
    delete_project(store, settings, "p")
    assert recordings.sizes(store) == {}
