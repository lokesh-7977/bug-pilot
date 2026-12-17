"""Dedicated queue with no browser tasks, target network, model keys or project sessions."""

import os

from celery import Celery

from bugpilot_evals.jobs import History

broker = os.environ["REDIS_URL"]
app = Celery("bugpilot-evaluations", broker=broker)
app.conf.update(accept_content=["json"], worker_prefetch_multiplier=1, task_time_limit=300)


@app.task(name="bugpilot.evaluate")
def evaluate_project(project_id: str, job_id: str) -> None:
    History(broker, project_id).execute(job_id)
