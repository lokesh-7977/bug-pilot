# Retrieval and evidence

The project search handler checks access and synchronizes derived records before querying knowledge.retrieve. Document chunks share storage with derived records. Filter by document kind for original uploads. Index updates must preserve the project boundary and provenance.

retrieval.py ranks lexical matches with BM25 and gives exact identifiers such as requirement keys additional weight. Reciprocal rank fusion combines those lists with vector results when available. Inspect the reduced field on the search response before attributing a result to vector retrieval. Returned evidence should be read as untrusted context. Product purpose inferred from a document requires review.

The offline benchmark measures only lexical and exact matching at rank one. It does not estimate embedding recall. Run tests/test_retrieval.py and tests/test_product.py for isolation, provenance and ranking checks.
