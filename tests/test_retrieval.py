"""Finding project knowledge: by exact name, by words and by meaning, only inside one project, with
the place it can be checked at, and without embedding anything twice."""
import pytest
from bugpilot_core import knowledge, knowledge_records
from bugpilot_core.database import (
    ApiContract,
    Base,
    FindingRecord,
    KnowledgeChunk,
    Project,
    Requirement,
    Store,
)
from bugpilot_core.retrieval import (
    Match,
    Record,
    WordIndex,
    assemble,
    fuse,
    names_in,
    ndcg_at,
    recall_at,
    reciprocal_rank,
    words_of,
)
from numpy import array, zeros
from qdrant_client import QdrantClient
from sqlalchemy import select

HANDBOOK = """# Orders

An order needs a valid address.

## Refunds

A refund is possible for 30 days. After that, only a manager can approve it.

# Accounts

## Passwords

The password must have at least 12 characters. See REQ-7 for the reset.
"""


class Embedder:
    """Stands in for the model: texts with the same words are near to each other."""
    count = 0

    def embed(self, texts):
        for text in texts:
            Embedder.count += 1
            yield self.vector(text)

    def query_embed(self, text):
        yield self.vector(text)

    @staticmethod
    def vector(text):
        made = zeros(knowledge.VECTOR_SIZE)
        for word in words_of(text):
            made[sum(map(ord, word)) * 7 % knowledge.VECTOR_SIZE] += 1
        return made if made.any() else array([1.0] * knowledge.VECTOR_SIZE)


@pytest.fixture
def store(database_url, monkeypatch):
    client = QdrantClient(":memory:")
    monkeypatch.setattr(client, "close", lambda **_: None)
    monkeypatch.setattr(knowledge, "_client", lambda settings: client)
    monkeypatch.setattr(knowledge, "_embedder", lambda model: Embedder())
    Embedder.count = 0
    store = Store(database_url)
    Base.metadata.create_all(store.engine)
    with store.session.begin() as session:
        session.add_all([Project(id="p", name="Shop", url="http://shop.test"),
                         Project(id="q", name="Other", url="http://other.test")])
    yield store
    store.engine.dispose()


def test_names_and_words_are_recognised():
    assert names_in("Does POST /api/orders follow REQ-12 and “Place order” in src/shop/cart.ts?") == [
        "POST /api/orders", "REQ-12", "Place order", "src/shop/cart.ts"]
    assert words_of("The monthlySalary of employees") == ["monthly", "salary", "employee"]


def test_an_exact_name_wins_over_many_words():
    records = [Record("a", "Refunds, refunds and more refunds for orders", ref="REQ-1"),
               Record("b", "Something short", ref="REQ-12"), Record("c", "It follows REQ-12 too")]
    index = WordIndex(records)
    assert index.exact("refunds in REQ-12", 10) == ["b", "c"]
    ranked = fuse({"exact": index.exact("refunds in REQ-12", 10),
                   "words": index.search("refunds in REQ-12", 10)})
    assert ranked[0][0] == "b" and set(ranked[0][2]) == {"exact", "words"}


def test_the_rest_of_the_section_comes_along_once_and_within_the_limit():
    records = [Record(str(n), f"Sentence {n} of the rule.", title="Rule", source="a.md", ordinal=n)
               for n in range(3)] + [Record("x", "Other", title="Other", source="a.md", ordinal=3)]
    found = assemble([Match(records[1], 1), Match(records[0], 0.9), Match(records[3], 0.8)], records,
                     5, 1000)
    assert [item["id"] for item in found] == ["1", "x"]
    assert found[0]["content"] == "\n\n".join(item.text for item in records[:3])
    long = [Record(str(n), "x" * 400 + str(n)) for n in range(5)]
    assert len(assemble([Match(item, 1) for item in long], long, 5, 1000)) == 2


def test_measures():
    found, right = ["a", "b", "c", "d"], {"b", "d"}
    assert recall_at(found, right, 3) == 0.5 and reciprocal_rank(found, right) == 0.5
    assert ndcg_at(["b", "d"], right, 2) == 1 and 0 < ndcg_at(found, right, 4) < 1
    assert recall_at([], right, 3) == 0 == reciprocal_rank([], right)


def test_parts_know_their_headings_and_lines():
    parts = knowledge.split(HANDBOOK.replace("A refund", "Word " * 300 + "A refund"))
    cut = [part for part in parts if part.title == "Orders › Refunds"]
    assert len(cut) > 1 and cut[0].before == "" and cut[0].text.endswith(cut[1].before)
    assert next(part for part in parts if "12 characters" in part.text).title == "Accounts › Passwords"
    assert knowledge.split(HANDBOOK)[0].line_start == 1
    # Each section is a part, and a heading without a text belongs to the next one.
    places = [(part.title, part.line_start, part.line_end) for part in knowledge.split(HANDBOOK)]
    assert places == [("Orders", 1, 3), ("Orders › Refunds", 5, 7), ("Accounts › Passwords", 9, 13)]


def test_only_changed_parts_are_embedded_again(store):
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK * 1 + "\n\n" + "More text. " * 100)
    first = Embedder.count
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK + "\n\n" + "More text. " * 100)
    assert Embedder.count == first > 1
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK + "\n\n" + "More text. " * 100 + "New end.")
    assert Embedder.count == first + 1
    with store.session() as session:
        assert {row.version for row in session.scalars(select(KnowledgeChunk))} != {""}


def test_knowledge_never_leaves_its_project(store):
    knowledge.ingest(store, "q", "secret.md", "The refund limit of the other project is 99 days.")
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK)
    assert all("99" not in item["content"] for item in knowledge.search(store, "p", "refund limit days"))
    # Even a vector store that answers with records of somebody else brings nothing back.
    with store.session() as session:
        foreign = [row.id for row in session.scalars(select(KnowledgeChunk).where(
            KnowledgeChunk.project_id == "q"))]
    found = knowledge.retrieve(store, "p", "unrelated", by_meaning=lambda *_: [
        (key, 0.9) for key in foreign])
    assert found.matches == []
    assert knowledge.remove_source(store, "q", "secret.md")
    assert knowledge.search(store, "q", "refund limit") == []


def test_the_search_goes_on_without_the_vector_store(store):
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK)

    def broken(*_):
        raise ConnectionError

    found = knowledge.retrieve(store, "p", "How many characters must a password have?", by_meaning=broken)
    assert found.reduced == "ConnectionError" and "12 characters" in found.matches[0]["content"]
    assert found.matches[0]["found_by"] == ["words"] and found.matches[0]["line_start"]


def test_tables_become_records_and_rejected_rules_do_not(store):
    with store.session.begin() as session:
        session.add_all([
            Requirement(project_id="p", number=7, status="accepted", title="Reset", feature="Login",
                        text="A reset link works once. The token=abc123secret is an example."),
            Requirement(project_id="p", number=8, status="rejected", title="Old", text="Links work twice."),
            ApiContract(project_id="p", name="Shop API", version=2, content_hash="x", document={
                "openapi": "3.0.0", "paths": {"/orders": {"post": {
                    "summary": "Place an order", "responses": {"201": {"description": "ok"}},
                    "requestBody": {"content": {"application/json": {"schema": {
                        "type": "object", "required": ["amount"], "properties": {
                            "amount": {"type": "integer", "maximum": 50}}}}}}}}}}),
            FindingRecord(project_id="p", fingerprint="f", title="Reset link works twice", category="rule",
                          severity="high", status="verified", first_run_id="r", last_run_id="r",
                          data={"expected": "It works once", "actual": "It worked twice"})])
    counts = knowledge_records.sync(store, "p")
    assert counts["changed"] == 3
    done = Embedder.count
    assert knowledge_records.sync(store, "p")["embedded"] == 0 and Embedder.count == done
    rule, *_ = knowledge.search(store, "p", "What does REQ-7 say?")
    assert rule["ref"] == "REQ-7" and "exact" in rule["found_by"] and "abc123secret" not in rule["content"]
    operation, *_ = knowledge.search(store, "p", "largest amount in POST /orders")
    assert (operation["ref"], operation["version"]) == ("POST /orders", "2")
    assert "not above 50" in operation["content"]
    assert all("twice." not in item["content"] for item in knowledge.search(store, "p", "links work"))
    # The documents of a project are listed without these records.
    assert knowledge.sources(store, "p") == []
    with store.session.begin() as session:
        session.scalars(select(Requirement).where(Requirement.number == 7)).one().status = "rejected"
    assert knowledge_records.sync(store, "p")["removed"] == 1


def test_parts_of_an_older_version_get_a_vector(store):
    with store.session.begin() as session:
        session.add(KnowledgeChunk(id="old", project_id="p", source="old.md", ordinal=0,
                                   content="Deliveries arrive on Friday.", content_hash="old"))
    assert knowledge_records.sync(store, "p")["embedded"] == 1
    found = knowledge.search(store, "p", "deliveries on friday")
    assert found[0]["found_by"] == ["words", "meaning"]
    # The document takes the place of its older version.
    knowledge.ingest(store, "p", "old.md", "Deliveries arrive on Monday.")
    assert [item["content"] for item in knowledge.search(store, "p", "deliveries")] == [
        "Deliveries arrive on Monday."]


def test_a_question_that_nothing_answers_gets_no_answer(store):
    knowledge.ingest(store, "p", "handbook.md", HANDBOOK)
    with store.session() as session:
        ids = [row.id for row in session.scalars(select(KnowledgeChunk))]

    def ask(question, near):
        return knowledge.retrieve(store, "p", question, by_meaning=lambda *_: [
            (key, near) for key in ids]).matches

    assert ask("Who won the football world cup?", 0.1) == []
    assert ask("Who won the football world cup?", 0.4)
    # A word or a name that is there counts, however far away the model thinks it is.
    assert ask("refund", 0.1)[0]["title"] == "Orders › Refunds"
    assert "REQ-7" in ask("What about REQ-7?", 0.1)[0]["content"]
