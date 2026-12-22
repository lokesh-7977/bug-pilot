"""Does the project search find the right text, and does it stay silent when there is none?

Real documents and questions, the real embedding model and the code that the product uses. Only the
stores are temporary. A right answer is a sentence, not the number of a part, so another way of
splitting documents can be compared with the same questions."""
import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from statistics import quantiles
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from bugpilot_core import knowledge
from bugpilot_core.database import Base, Project, Store

ROOT = Path(__file__).parent / "rag"
PROJECTS = ("shop", "other")
# A model reads the first texts most, and a person reads no more than these.
FIRST_CHARS = 2_000
TIMEOUT_MS = 2_000


def questions() -> list[dict]:
    return [json.loads(line) for line in (ROOT / "questions.jsonl").read_text("utf-8").splitlines()]


def digest() -> str:
    found = hashlib.sha256()
    for path in sorted(ROOT.rglob("*.*")):
        # The same on every system, whatever git does with the ends of lines.
        found.update(path.name.encode() + path.read_bytes().replace(b"\r\n", b"\n"))
    return found.hexdigest()


def expected_rows() -> list[tuple[str, str, int]]:
    """Everything that has to be measured, as the id, the task and the time limit."""
    rows = []
    for item in questions():
        rows += [(f"{item['id']}-isolated", "isolated", TIMEOUT_MS)]
        if item["answers"]:
            rows += [(f"{item['id']}-first", "first", TIMEOUT_MS),
                     (f"{item['id']}-answered", "answered", TIMEOUT_MS)]
            for number in range(len(item["answers"])):
                rows += [(f"{item['id']}-found-{number}", "found", TIMEOUT_MS),
                         (f"{item['id']}-words-{number}", "found_without_vectors", TIMEOUT_MS)]
        else:
            rows += [(f"{item['id']}-refused", "refused", TIMEOUT_MS)]
    return rows


@contextmanager
def filled() -> Iterator[Store]:
    """Two projects with their documents and records, in stores that are gone afterwards."""
    with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        url = f"sqlite+pysqlite:///{Path(folder).as_posix()}/rag.db"
        with patch.dict(os.environ, {"DATABASE_URL": url, "QDRANT_URL": ":memory:",
                                     "QDRANT_COLLECTION": "rag"}):
            knowledge._connect.cache_clear()
            store = Store(url)
            try:
                Base.metadata.create_all(store.engine)
                with store.session.begin() as session:
                    session.add_all([Project(id=name, name=name, url=f"http://{name}.test")
                                     for name in PROJECTS])
                for name in PROJECTS:
                    for path in sorted((ROOT / name).glob("*.md")):
                        knowledge.ingest(store, name, path.name, path.read_text("utf-8"))
                knowledge.index_records(store, "shop", [
                    knowledge.chunk("shop", item.get("source") or f"{item['kind']}#{item['ref']}", 0,
                                    item["text"], kind=item["kind"], ref=item["ref"],
                                    title=item.get("title", ""))
                    for item in json.loads((ROOT / "records.json").read_text("utf-8"))])
                yield store
            finally:
                store.engine.dispose()
                knowledge._connect.cache_clear()


def without_vectors(*_) -> list[tuple[str, float]]:
    raise ConnectionError


def evaluate() -> dict:
    from bugpilot_evals.runner import RULES, gate, score

    rows: list[dict] = []
    times: list[float] = []
    with filled() as store:
        foreign = [path.read_text("utf-8") for path in (ROOT / "other").glob("*.md")]
        knowledge.search(store, "shop", "Load the model first, so that it is not measured")
        for item in questions():
            began = perf_counter()
            found = knowledge.retrieve(store, "shop", item["question"])
            ms = (perf_counter() - began) * 1000
            times.append(ms)
            texts = [match["content"] for match in found.matches]
            first = "\n".join(texts)[:FIRST_CHARS]
            words = "\n".join(match["content"] for match in knowledge.retrieve(
                store, "shop", item["question"], by_meaning=without_vectors).matches)[:FIRST_CHARS]

            def row(name: str, task: str, passed: bool, item=item, ms=ms) -> None:
                rows.append({"id": f"{item['id']}-{name}", "task": task, "ms": ms, "passed": passed,
                             "kind": item["kind"], "split": item["split"]})

            row("isolated", "isolated", not any(text in other for text in texts for other in foreign))
            if not item["answers"]:
                row("refused", "refused", not texts)
                continue
            row("first", "first", bool(texts) and any(text in texts[0] for text in item["answers"]))
            row("answered", "answered", bool(texts))
            for number, text in enumerate(item["answers"]):
                row(f"found-{number}", "found", text in first)
                row(f"words-{number}", "found_without_vectors", text in words)

    def rates(chosen: list[dict]) -> dict:
        return {task: score(sum(row["passed"] for row in chosen if row["task"] == task),
                            sum(row["task"] == task for row in chosen)) for task in RULES["rag"]}

    metrics = rates(rows)
    middle, slow = quantiles(times, n=20)[9], quantiles(times, n=20)[18]
    return {
        "dataset": "rag", "digest": digest(), "mode": "deterministic", "version": RULES["version"],
        "model": knowledge.EMBEDDING_MODEL, "metrics": metrics, "cases": rows,
        "splits": {name: rates([row for row in rows if row["split"] == name])
                   for name in ("development", "test")},
        "kinds": {name: rates([row for row in rows if row["kind"] == name])
                  for name in dict.fromkeys(row["kind"] for row in rows)},
        "latency_ms": {"p50": round(middle, 1), "p95": round(slow, 1)},
        "gate": gate(metrics, "rag"), "release": "blocked", "cost_usd": 0,
    }
