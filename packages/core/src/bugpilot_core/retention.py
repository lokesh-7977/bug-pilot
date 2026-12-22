"""Delete artifacts of finished runs after the configured time, or when they need too much space."""
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select

from bugpilot_core import recordings
from bugpilot_core.config import Settings
from bugpilot_core.database import Event, Recording, Run, Store
from bugpilot_core.lifecycle import STREAMING


def size(directory: Path) -> int:
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def purge_artifacts(store: Store, settings: Settings, now: datetime | None = None) -> list[str]:
    """Return purged run IDs. Reports stay. Files and recordings are removed."""
    days, quota = settings.artifact_retention_days, settings.artifact_quota_mb * 1_000_000
    root = settings.artifact_dir.resolve()
    if not (days or quota) or not root.is_dir():
        return []
    present = [path.name for path in root.iterdir() if path.is_dir() and not path.is_symlink()]
    if not present:
        return []
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    ended = func.max(Event.created_at)
    with store.session() as session:
        # Only directories named after a finished run are eligible; anything else is left alone.
        finished = (select(Run.id).join(Event, Event.run_id == Run.id)
                    .where(Run.id.in_(present), Run.status.not_in(STREAMING)).group_by(Run.id))
        expired = list(session.scalars(finished.having(ended < cutoff))) if days else []
        oldest = list(session.scalars(finished.order_by(ended))) if quota else []
    too_many: list[str] = []
    if quota:
        recorded = recordings.sizes(store)
        sizes = {run_id: size(root / run_id) + recorded.get(run_id, 0) for run_id in present}
        used = sum(sizes.values()) - sum(sizes[run_id] for run_id in expired)
        for run_id in oldest:
            if used <= quota:
                break
            if run_id not in expired:
                too_many.append(run_id)
                used -= sizes[run_id]
    for run_id in [*expired, *too_many]:
        shutil.rmtree(root / run_id)
        with store.session.begin() as session:
            session.execute(delete(Recording).where(Recording.run_id == run_id))
        store.event(run_id, "artifacts_expired", {
            "retention_days": days, "reason": "space" if run_id in too_many else "age",
        })
    return [*expired, *too_many]
