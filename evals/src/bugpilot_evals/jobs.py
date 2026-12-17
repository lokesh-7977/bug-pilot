"""Project-scoped evaluation history retained for seven days."""
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel
from redis import Redis

from bugpilot_evals.runner import evaluate

TTL = 604800


class Metric(BaseModel):
    passed: int
    total: int
    rate: float | None
    ci95: list[float] | None


class Job(BaseModel):
    id: str
    dataset: str
    created: str
    status: str
    metrics: dict[str, Metric] | None = None
    report: dict | None = None


class History:
    def __init__(self, url: str, project: str):
        self.db = Redis.from_url(url, decode_responses=True, socket_timeout=3)
        self.key = "bugpilot:eval:v1:" + project

    def list(self) -> list[Job]:
        return sorted([Job.model_validate_json(row) for row in self.db.hvals(self.key)],
                      key=lambda job: job.created, reverse=True)

    def save(self, job: Job) -> None:
        with self.db.pipeline() as pipe:
            pipe.hset(self.key, job.id, job.model_dump_json())
            pipe.expire(self.key, TTL)
            pipe.execute()

    def create(self, dataset: str) -> Job | None:
        with self.db.lock(self.key+":lock", timeout=10, blocking_timeout=4):
            jobs = self.list()
            now = datetime.now(UTC)
            for previous in jobs:
                if previous.status in {"queued", "running"}:
                    if (now-datetime.fromisoformat(previous.created)).total_seconds() < 600:
                        return None
                    previous.status = "expired"
                    self.save(previous)
            for old in jobs[49:]:
                self.db.hdel(self.key, old.id)
            job = Job(id=uuid4().hex, dataset=dataset, created=now.isoformat(), status="queued")
            self.save(job)
            return job

    def transition(self, job_id: str, allowed: set[str], state: str,
                   report: dict | None = None) -> Job | None:
        with self.db.lock(self.key+":lock", timeout=10, blocking_timeout=4):
            job = next((item for item in self.list() if item.id == job_id), None)
            if not job or job.status not in allowed:
                return None
            job.status = state
            if report:
                job.report = report
                job.metrics = {k: Metric(**v) for k,v in report["metrics"].items()}
            self.save(job)
            return job

    def execute(self, job_id: str) -> None:
        job = self.transition(job_id, {"queued"}, "running")
        if job:
            try:
                result = evaluate(job.dataset)
            except Exception:
                self.transition(job_id, {"running"}, "error")
                raise
            self.transition(job_id, {"running"}, result["gate"], result)
