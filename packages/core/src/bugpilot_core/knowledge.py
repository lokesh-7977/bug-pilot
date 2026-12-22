"""Project-scoped knowledge: indexing, and retrieval by meaning, words and exact names.

PostgreSQL holds every text and decides who may read it. Qdrant only holds vectors, so a vector that
is left over or belongs elsewhere can never bring a text back. When Qdrant is not reachable, the
search goes on with words and names, and says so."""
import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from fastembed import TextEmbedding
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from bugpilot_core import connections
from bugpilot_core.config import Settings
from bugpilot_core.database import KnowledgeChunk, Store
from bugpilot_core.reliability import digest
from bugpilot_core.retrieval import Match, Record, WordIndex, assemble, fuse

MAX_SOURCE_CHARS = 200_000
# The embedding model reads 256 tokens and ignores the rest, so longer parts could not be found.
MAX_CHUNK_CHARS = 900
MAX_CHUNKS = 2_000
# When a section had to be cut, the next part is embedded together with the end of the one before.
OVERLAP_CHARS = 110
VECTOR_SIZE = 384
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CANDIDATES = 30
MAX_CONTEXT_CHARS = 8_000
# Below this similarity nothing in the project is about the question. Measured with `bugpilot eval
# rag`: no question that has an answer was below it.
RELATED = 0.25
DOCUMENT = "document"


@dataclass
class Part:
    text: str
    # The headings above it, such as “Orders › Refunds”.
    title: str = ""
    line_start: int = 1
    line_end: int = 1
    # The end of the part before, when a section was cut here.
    before: str = ""


def split(content: str) -> list[Part]:
    """One part for each section. Nothing is lost, and only a long section is cut.

    Two sections in one part would share one vector, which is then near to neither subject."""
    if len(content) > MAX_SOURCE_CHARS:
        raise ValueError(f"Source exceeds {MAX_SOURCE_CHARS} characters")
    headings: dict[int, str] = {}
    parts: list[Part] = []
    current: Part | None = None
    position = 0
    for section in re.split(r"(?=^#{1,4}\s)|\n\s*\n", content, flags=re.M):
        place = content.find(section, position)
        position = place + len(section)
        line = content.count("\n", 0, place + len(section) - len(section.lstrip())) + 1
        section = section.strip()
        if not section:
            continue
        if heading := re.match(r"(#{1,4})\s+(.*)", section):
            level = len(heading[1])
            headings = {key: text for key, text in headings.items() if key < level}
            headings[level] = heading[2].strip(" #")
        title = " › ".join(headings[key] for key in sorted(headings))[:300]
        before = ""
        while len(section) > MAX_CHUNK_CHARS:
            if current:
                parts.append(current)
                current = None
            cut = section.rfind(" ", 0, MAX_CHUNK_CHARS)
            cut = cut if cut > 0 else MAX_CHUNK_CHARS
            piece = section[:cut].strip()
            end = line + section[:cut].count("\n")
            parts.append(Part(piece, title, line, end, before))
            before, line = piece[-OVERLAP_CHARS:], end
            section = section[cut:].strip()
        end = line + section.count("\n")
        # A heading without a text of its own belongs to what follows it.
        bare = current is not None and re.fullmatch(r"(#{1,4}\s.*\s*)+", current.text) is not None
        if current and (len(current.text) + len(section) + 2 > MAX_CHUNK_CHARS
                        or not (title == current.title or bare and title.startswith(current.title))):
            parts.append(current)
            current = None
        if current:
            current.text, current.title, current.line_end = f"{current.text}\n\n{section}", title, end
        else:
            current = Part(section, title, line, end, before)
    if current:
        parts.append(current)
    if len(parts) > MAX_CHUNKS:
        raise ValueError(f"The document has more than {MAX_CHUNKS} sections. Split it")
    return parts


def chunk_markdown(source: str, content: str) -> list[str]:
    del source
    return [part.text for part in split(content)]


# Vectors

def _settings(store: Store) -> Settings:
    """With the key of the vector store that somebody saved in the dashboard."""
    return connections.apply(store, Settings())


@lru_cache(maxsize=4)
def _connect(url: str, key: str) -> QdrantClient:
    return QdrantClient(url, api_key=key or None, timeout=10)


def _client(settings: Settings) -> QdrantClient:
    """One connection for all searches, because opening one takes longer than a search."""
    return _connect(settings.qdrant_url, settings.qdrant_api_key)


@lru_cache(maxsize=1)
def _embedder(settings_model: str) -> TextEmbedding:
    return TextEmbedding(model_name=settings_model)


def _ensure_collection(client: QdrantClient, collection: str) -> None:
    if not client.collection_exists(collection):
        client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(size=VECTOR_SIZE, distance=models.Distance.COSINE),
        )
        client.create_payload_index(collection, "project_id", models.PayloadSchemaType.KEYWORD)
        client.create_payload_index(collection, "source", models.PayloadSchemaType.KEYWORD)


def embedded_text(row: KnowledgeChunk) -> str:
    """What the model reads: the part with its headings, so that “It is 30 days” has a subject."""
    return "\n".join(item for item in (row.ref, row.title, row.before, row.content) if item)


def _hash(text: str) -> str:
    """The model belongs to it, because vectors of two models cannot be compared."""
    return hashlib.sha256(f"{EMBEDDING_MODEL}\n{text}".encode()).hexdigest()


def _point(project_id: str, chunk_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"{project_id}:{chunk_id}"))


def _write_vectors(client: QdrantClient, collection: str, project_id: str,
                   rows: list[KnowledgeChunk], stored: dict[str, list[float]]) -> int:
    """Returns how many texts had to be embedded. Equal texts of a project are embedded once."""
    if not rows:
        return 0
    _ensure_collection(client, collection)
    missing = {row.content_hash: embedded_text(row) for row in rows if row.content_hash not in stored}
    vectors = {key: vector.tolist() for key, vector in zip(
        missing, _embedder(EMBEDDING_MODEL).embed(list(missing.values())), strict=True)}
    client.upsert(collection_name=collection, wait=True, points=[models.PointStruct(
        id=_point(project_id, row.id), vector=stored.get(row.content_hash) or vectors[row.content_hash],
        payload={"project_id": project_id, "source": row.source, "kind": row.kind,
                 "chunk_id": row.id, "content_hash": row.content_hash}) for row in rows])
    return len(missing)


def _known_vectors(client: QdrantClient, collection: str, project_id: str,
                   rows: list[KnowledgeChunk]) -> dict[str, list[float]]:
    if not rows or not client.collection_exists(collection):
        return {}
    points = client.retrieve(collection, [_point(project_id, row.id) for row in rows],
                             with_payload=["content_hash"], with_vectors=True)
    return {str((point.payload or {}).get("content_hash")): point.vector for point in points
            if isinstance(point.vector, list)}  # type: ignore[misc]


def _delete_points(client: QdrantClient, collection: str, project_id: str, ids: list[str]) -> None:
    if ids and client.collection_exists(collection):
        client.delete(collection, models.PointIdsList(points=[
            _point(project_id, chunk_id) for chunk_id in ids]), wait=True)


# Indexing

def _replace(store: Store, project_id: str, mine: tuple, wanted: list[KnowledgeChunk]) -> dict[str, int]:
    """Make the stored records of one source equal to the wanted ones. Only what changed is embedded.

    Vectors are written first and removed last, so a failure never leaves a text without a vector."""
    settings = _settings(store)
    client = _client(settings)
    with store.session.begin() as session:
        stored = list(session.scalars(select(KnowledgeChunk).where(
            KnowledgeChunk.project_id == project_id, *mine)))
        before = {row.id: row for row in stored}
        after = {row.id: row for row in wanted}
        changed = [row for key, row in after.items()
                   if key not in before or before[key].content_hash != row.content_hash]
        gone = [key for key in before if key not in after]
        counts = {"changed": len(changed), "removed": len(gone), "embedded": 0}
        if changed:
            reused = _known_vectors(client, settings.qdrant_collection, project_id, stored)
            counts["embedded"] = _write_vectors(
                client, settings.qdrant_collection, project_id, changed, reused)
        # First what is gone: a record of an older version may stand in the same place.
        for key in gone:
            session.delete(before[key])
        session.flush()
        for key, row in after.items():
            if key in before:
                for name in FIELDS:
                    setattr(before[key], name, getattr(row, name))
            else:
                session.add(row)
        session.flush()
        _delete_points(client, settings.qdrant_collection, project_id, gone)
    _forget(project_id)
    return counts


FIELDS = ("source", "ordinal", "content", "content_hash", "kind", "ref", "title", "before", "version",
          "line_start", "line_end")


def chunk(project_id: str, source: str, ordinal: int, content: str, **more: Any) -> KnowledgeChunk:
    """The same place of the same source always has the same id, so that a change is an update."""
    row = KnowledgeChunk(
        id=str(uuid5(NAMESPACE_URL, f"{project_id}:{more.get('kind', DOCUMENT)}:{source}:{ordinal}")),
        project_id=project_id, source=source, ordinal=ordinal, content=content, **{
            "kind": DOCUMENT, "ref": "", "title": "", "before": "", "version": "", "line_start": None,
            "line_end": None, **more})
    row.content_hash = _hash(embedded_text(row))
    return row


def ingest(store: Store, project_id: str, source: str, content: str) -> list[dict]:
    source = source.strip()
    if not source or len(source) > 500:
        raise ValueError("Source name must be 1-500 characters")
    parts = split(content)
    if not parts:
        raise ValueError("No readable text found")
    version = hashlib.sha256(content.encode()).hexdigest()[:12]
    rows = [chunk(project_id, source, ordinal, part.text, title=part.title, before=part.before,
                  version=version, line_start=part.line_start, line_end=part.line_end)
            for ordinal, part in enumerate(parts)]
    shown = [{"id": row.id, "source": source, "ordinal": row.ordinal, "characters": len(row.content),
              "content_hash": row.content_hash} for row in rows]
    _replace(store, project_id, (KnowledgeChunk.source == source, KnowledgeChunk.kind == DOCUMENT), rows)
    return shown


def reindex_documents(store: Store, project_id: str) -> int:
    """Give vectors to parts that were stored by an older version or for another model."""
    settings = _settings(store)
    with store.session.begin() as session:
        old = [row for row in session.scalars(select(KnowledgeChunk).where(
            KnowledgeChunk.project_id == project_id, KnowledgeChunk.kind == DOCUMENT))
            if row.content_hash != _hash(embedded_text(row))]
        for row in old:
            row.content_hash = _hash(embedded_text(row))
        if old:
            _write_vectors(_client(settings), settings.qdrant_collection, project_id, old, {})
    if old:
        _forget(project_id)
    return len(old)


def index_records(store: Store, project_id: str, rows: list[KnowledgeChunk]) -> dict[str, int]:
    """Index what is known from tables: requirements, API operations, screens, findings and so on."""
    return _replace(store, project_id, (KnowledgeChunk.kind != DOCUMENT,), rows)


# Searching

_INDEXES: OrderedDict[str, tuple[str, WordIndex]] = OrderedDict()
_LOCK = Lock()


def _forget(project_id: str) -> None:
    with _LOCK:
        _INDEXES.pop(project_id, None)


def _word_index(session: Session, project_id: str) -> WordIndex:
    """Kept in memory until a text of the project changes."""
    rows = session.execute(select(KnowledgeChunk.id, KnowledgeChunk.content_hash).where(
        KnowledgeChunk.project_id == project_id).order_by(KnowledgeChunk.id)).all()
    state = digest([tuple(row) for row in rows])
    with _LOCK:
        kept = _INDEXES.get(project_id)
        if kept and kept[0] == state:
            _INDEXES.move_to_end(project_id)
            return kept[1]
    index = WordIndex([Record(
        id=row.id, text=row.content, kind=row.kind, ref=row.ref, title=row.title, source=row.source,
        ordinal=row.ordinal, version=row.version, line_start=row.line_start, line_end=row.line_end,
    ) for row in session.scalars(select(KnowledgeChunk).where(
        KnowledgeChunk.project_id == project_id).order_by(KnowledgeChunk.source, KnowledgeChunk.ordinal))])
    with _LOCK:
        _INDEXES[project_id] = (state, index)
        while len(_INDEXES) > 20:
            _INDEXES.popitem(last=False)
    return index


def _by_meaning(store: Store, project_id: str, query: str) -> list[tuple[str, float]]:
    """The nearest records, each with its similarity from -1 to 1."""
    settings = _settings(store)
    client = _client(settings)
    if not client.collection_exists(settings.qdrant_collection):
        return []
    vector = next(iter(_embedder(EMBEDDING_MODEL).query_embed(query))).tolist()
    result = client.query_points(
        collection_name=settings.qdrant_collection, query=vector, limit=CANDIDATES,
        query_filter=models.Filter(must=[models.FieldCondition(
            key="project_id", match=models.MatchValue(value=project_id))]),
        with_payload=["chunk_id"])
    return [(str(point.payload["chunk_id"]), point.score) for point in result.points
            if point.payload and "chunk_id" in point.payload]


@dataclass
class Retrieved:
    matches: list[dict]
    # Set when the search by meaning was not possible.
    reduced: str = ""


def retrieve(store: Store, project_id: str, query: str, limit: int = 8, kinds: set[str] | None = None,
             max_chars: int = MAX_CONTEXT_CHARS, by_meaning=_by_meaning) -> Retrieved:
    """The texts of this project that fit a question best, with the place each one comes from.

    Nothing is returned when no text is about the question. The least bad text would look like an
    answer, to a person and to a model."""
    query = query.strip()[:1000]
    if not query:
        return Retrieved([])
    with store.session() as session:
        index = _word_index(session, project_id)
    if not index.records:
        return Retrieved([])
    reduced = ""
    try:
        meaning = by_meaning(store, project_id, query)
    except (ApiException, OSError, ValueError) as exc:
        meaning, reduced = [], type(exc).__name__
    meaning = [(key, near) for key, near in meaning if key in index.places]
    exact = index.exact(query, CANDIDATES)
    if not (reduced or exact or any(near >= RELATED for _, near in meaning) or index.covers(query)):
        return Retrieved([])
    # Only records that the database gave for this project. A vector alone proves nothing.
    records = {item.id: item for item in index.records if not kinds or item.kind in kinds}
    ranked = fuse({
        "exact": [key for key in exact if key in records],
        "words": [key for key in index.search(query, CANDIDATES * 2) if key in records][:CANDIDATES],
        "meaning": [key for key, _ in meaning if key in records]})
    matches = [Match(records[key], score, ways) for key, score, ways in ranked[:CANDIDATES * 2]]
    return Retrieved(assemble(matches, index.records, max(1, min(limit, 20)), max_chars), reduced)


def search(store: Store, project_id: str, query: str, limit: int = 8) -> list[dict]:
    return retrieve(store, project_id, query, limit).matches


# Removing

def delete_vectors(settings: Settings, project_id: str, source: str | None = None) -> None:
    conditions: list = [
        models.FieldCondition(key="project_id", match=models.MatchValue(value=project_id))
    ]
    if source is not None:
        conditions += [
            models.FieldCondition(key="source", match=models.MatchValue(value=source))]
    client = _client(settings)
    if client.collection_exists(settings.qdrant_collection):
        client.delete(
            collection_name=settings.qdrant_collection,
            points_selector=models.FilterSelector(filter=models.Filter(must=conditions)),
            wait=True,
        )


def remove_source(store: Store, project_id: str, source: str) -> bool:
    """Vectors go first: a failure keeps the source listed so that it can be removed again."""
    owned = (KnowledgeChunk.project_id == project_id, KnowledgeChunk.source == source,
             KnowledgeChunk.kind == DOCUMENT)
    with store.session.begin() as session:
        if session.scalar(select(KnowledgeChunk.id).where(*owned).limit(1)) is None:
            return False
        delete_vectors(_settings(store), project_id, source)
        session.execute(delete(KnowledgeChunk).where(*owned))
    _forget(project_id)
    return True


def sources(store: Store, project_id: str) -> list[dict]:
    with store.session() as session:
        rows = session.execute(select(KnowledgeChunk.source,
            func.count(KnowledgeChunk.id).label("chunks")).where(
                KnowledgeChunk.project_id == project_id, KnowledgeChunk.kind == DOCUMENT)
                .group_by(KnowledgeChunk.source))
        return [{"source": source, "chunks": count} for source, count in rows]
