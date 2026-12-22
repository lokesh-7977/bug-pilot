# Retrieval and evidence

The project search checks access, brings the records made from tables up to date and then calls `knowledge.retrieve`. PostgreSQL holds every text and decides who may read it. Qdrant holds only vectors, so a vector that belongs elsewhere never brings a text back.

1. **Splitting** (`knowledge.split`): one part for each section of a document, with its headings and lines. Only a section above 900 characters is cut. Parts of several sections shared one vector before, which was near to none of their subjects.
2. **Three rankings:** exact names such as `REQ-12` or `POST /api/orders`, words (BM25), and meaning (`all-MiniLM-L6-v2`, 384 dimensions, on the processor).
3. **Fusion** (`retrieval.fuse`): reciprocal rank fusion. An exact name counts most, and words count a quarter of the meaning.
4. **Silence:** when no text is similar enough (0.25), no name matches and no record has most of the words, the search returns nothing. The least bad text would look like an answer.
5. **Context** (`retrieval.assemble`): the best texts with their neighbours of the same section, their source, version and lines, at most 8,000 characters.

Without Qdrant the search goes on with names and words, and the field `reduced` says so. Texts that were found are untrusted context for a model. A product purpose that a model derived from a document needs a review.

## Measuring it

```sh
bugpilot eval run --dataset rag --output rag.json
```

The dashboard runs the same under Evaluations. It uses 78 questions about a shop with 11 documents and 23 records: paraphrased, by keyword, by name, with several answers, without an answer, against a page stuffed with keywords, and about a second project. An answer is a sentence and not the number of a part, so another way of splitting can be compared. Parameters were chosen with the development half only.

| Check                                          | Before | Now  | Gate |
| ---------------------------------------------- | ------ | ---- | ---- |
| Answer in the first 2,000 characters           | 88%    | 99%  | 95%  |
| Answer in the first result                     | -      | 74%  | 70%  |
| Finds something when there is an answer        | 100%   | 100% | 100% |
| Finds nothing when there is no answer          | 0%     | 69%  | 60%  |
| Shows no text of another project               | 100%   | 100% | 100% |
| Answer found while the vector store is missing | -      | 78%  | 70%  |

The 88% come from an experiment with the parts and weights used before, on the same questions. One question took 39 ms in the middle and 145 ms at the 95th percentile, on a laptop.

Tried and not used, because the numbers did not justify it: `bge-small-en-v1.5` (no better), a re-ranking model (`ms-marco-MiniLM-L-6-v2`, about the same result for 160 ms more per question) and `jina-reranker-v1-turbo-en` (worse and slower).

**Limits:** one synthetic English project. A question close to the subject of a project but without an answer still gets the nearest texts, in 5 of 16 cases. Documents uploaded before this version keep their old parts until they are uploaded again.
