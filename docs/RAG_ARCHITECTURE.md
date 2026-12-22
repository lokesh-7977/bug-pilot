# Retrieval and evidence

The project search checks access, brings the records made from tables up to date and then calls `knowledge.retrieve`. PostgreSQL holds every text and decides who may read it. Qdrant holds only vectors, so a vector that belongs elsewhere never brings a text back.

1. **Splitting** (`knowledge.split`): one part for each section of a document, with its headings and lines. Only a section above 900 characters is cut. Parts of several sections shared one vector before, which was near to none of their subjects.
2. **Three rankings:** exact names such as `REQ-12` or `POST /api/orders`, words (BM25), and meaning (`all-MiniLM-L6-v2`, 384 dimensions, on the processor).
3. **Fusion** (`retrieval.fuse`): reciprocal rank fusion. An exact name counts most, and words count a quarter of the meaning.
4. **Silence:** when no text is similar enough (0.25), no name matches and no record has most of the words, the search returns nothing. The least bad text would look like an answer.
5. **Context** (`retrieval.assemble`): the best texts with their neighbours of the same section, their source, version and lines, at most 8,000 characters.

The offline benchmark measures only lexical and exact matching at rank one. It does not estimate embedding recall. Run tests/test_retrieval.py and tests/test_product.py for isolation, provenance and ranking checks.
