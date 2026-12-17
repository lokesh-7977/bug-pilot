"""Kill a dedicated Linux worker during a real POST, then use the durable dispatch."""

import json
import os
import subprocess
import sys
import threading
from datetime import timedelta
from uuid import uuid4

import pytest
from bugpilot_core.contracts import Budget, RunRequest
from bugpilot_core.database import Base, Dispatch, Event, Project, Run, Store, WorkflowRecord, now
from bugpilot_core.lifecycle import reconcile_expired
from bugpilot_evals.apps.base import App, Response
from sqlalchemy import select


class Registry(App):
    def __init__(self):
        super().__init__()
        self.sent = threading.Event()

    def answer(self, request):
        if request.method == "POST" and request.path == "/save":
            self.changed("create", "contacts", request.body)
            self.sent.set()
            return Response(201, {"saved": True}, delay=2 if len(self.changes) == 1 else 0)
        return Response(
            200,
            """<!doctype html><title>Contacts</title>
        <form><label>Full name<input required name="contact"></label>
        <button>Save contact</button></form><p role="status"></p>
        <script>document.forms[0].onsubmit=async e=>{
         e.preventDefault();
         await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json'},
           body:JSON.stringify(Object.fromEntries(new FormData(e.target)))});
         document.querySelector('p').textContent='Contact saved'
        }</script>""",
            "text/html",
        )


@pytest.mark.skipif(
    sys.platform == "win32" or not os.getenv("BUGPILOT_TEST_DATABASE_URL"),
    reason="Linux PostgreSQL checkpointer",
)
def test_recover_committed_request(database_url, tmp_path):
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    run_id = str(uuid4())
    with Registry() as app:
        request = RunRequest(
            project_id="p",
            objective="Check contacts",
            whole_site=True,
            authorize_synthetic_submissions=True,
            audits=["runtime"],
            budget=Budget(max_seconds=180, max_scenarios=3, max_tools=500),
        )
        with store.session.begin() as session:
            session.add(Project(id="p", name="Registry", url=app.url))
            session.flush()
            session.add(Run(id=run_id, project_id="p", request=request.model_dump()))
        script = """
import json,sys,os
dsn,target,folder,run_id,generation=json.load(sys.stdin)
os.environ.update(DATABASE_URL=dsn,ALLOWED_ORIGINS=target,TRUSTED_LOCAL_MODE='true',ARTIFACT_DIR=folder)
from bugpilot_worker.main import execute
execute.run(run_id,generation)
"""

        def start(generation):
            child = subprocess.Popen(
                [sys.executable, "-c", script],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            json.dump([database_url, app.url, str(tmp_path), run_id, generation], child.stdin)
            child.stdin.close()
            return child

        first = start(0)
        try:
            assert app.sent.wait(65)
        finally:
            if first.poll() is None:
                first.kill()
            first.wait(timeout=15)
        with store.session.begin() as session:
            run = session.get(Run, run_id)
            assert run.status == "running"
            run.lease_until = now() - timedelta(seconds=1)
        assert reconcile_expired(store) == 1
        assert reconcile_expired(store) == 0
        with store.session() as session:
            generation = session.scalar(
                select(Dispatch.generation).where(Dispatch.run_id == run_id)
            )
            assert generation == 1
        second = start(generation)
        try:
            assert second.wait(timeout=150) == 0
        finally:
            if second.poll() is None:
                second.kill()
                second.wait()
        with store.session() as session:
            run = session.get(Run, run_id)
            assert run.status == "completed", (run.status, run.report.get("error"))
            assert len(run.report["scenario_results"]) >= 2
            assert any(r["status"] == "uncertain" for r in run.report["scenario_results"])
            assert any(
                w.data["cleanup"].startswith("Unknown submission")
                for w in session.scalars(
                    select(WorkflowRecord).where(WorkflowRecord.run_id == run_id)
                )
            )
            assert session.scalar(select(Event.id).where(Event.kind == "workflow_report"))
        assert sum(c["record"] == app.changes[0]["record"] for c in app.changes) == 1
    store.engine.dispose()
