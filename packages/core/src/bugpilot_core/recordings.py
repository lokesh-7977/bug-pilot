"""Recordings of the browser. The database keeps them with the run and the defect they show.

The browser can only record into a file. When a run ends, its files are moved into the database, so
a recording is deleted, backed up and protected together with everything else about the run."""
import re
from pathlib import Path

from sqlalchemy import func, select

from bugpilot_core.database import Recording, Run, Store

KIND = "video/webm"


def keep(store: Store, run_id: str, directory: Path) -> int:
    """Move the finished recordings of a run into the database. A file goes when its row is stored."""
    kept = 0
    for path in sorted(directory.glob("*.webm")):
        data = path.read_bytes()
        with store.session.begin() as session:
            if session.get(Run, run_id) is None:
                return kept
            row = session.scalar(select(Recording).where(
                Recording.run_id == run_id, Recording.name == path.name))
            if row is None:
                row = Recording(run_id=run_id, name=path.name)
                session.add(row)
            row.data, row.size = data, len(data)
        path.unlink()
        kept += 1
    return kept


def size_of(store: Store, run_id: str, name: str) -> int | None:
    with store.session() as session:
        return session.scalar(select(Recording.size).where(
            Recording.run_id == run_id, Recording.name == name))


def read(store: Store, run_id: str, name: str, start: int, length: int) -> bytes:
    """A piece of a recording, because a player asks for pieces when somebody jumps in it."""
    with store.session() as session:
        return bytes(session.scalar(select(func.substr(Recording.data, start + 1, length)).where(
            Recording.run_id == run_id, Recording.name == name)) or b"")


def asked_part(header: str | None, size: int) -> tuple[int, int] | None:
    """First and last byte of a Range header. Null for a header that asks for all or for several.

    Raises ValueError when the part is outside the recording."""
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", (header or "").strip())
    if not match or not any(match.groups()):
        return None
    if match[1]:
        first, last = int(match[1]), min(int(match[2] or size - 1), size - 1)
    else:
        first, last = max(0, size - int(match[2])), size - 1
    if first > last:
        raise ValueError("The part is outside the recording")
    return first, last


def sizes(store: Store) -> dict[str, int]:
    """Bytes of the recordings of each run."""
    with store.session() as session:
        rows = session.execute(select(Recording.run_id, func.sum(Recording.size)).group_by(Recording.run_id))
        return {run_id: int(total) for run_id, total in rows}
