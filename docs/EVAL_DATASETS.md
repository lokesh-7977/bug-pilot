# Dataset registry

The folder `rag` holds the documents, records and questions for the project search. See RAG_ARCHITECTURE.md.

The package directory datasets contains one v1.jsonl per split. Development uses staff, validation uses shop, holdout uses SaaS and adversarial uses API. Smoke aliases development. Each split contains 42 records including 10 retrieval, 10 route, 5 submission, 5 scope, 4 memory, 4 product and 4 workflow checks. The cases are contract examples with shared patterns. They do not represent 168 independent application journeys.

Each record has a stable ID, split, application, fixture version, task, input, expected value, negative flag, severity, oracle and timeout. Review labels before executing. Add a new dataset version when changing expectations. Keep previous report hashes with results.

Only the input is passed to the adapter. Live and replay are limited to development. Docker runtime layers exclude holdout labels. Only the dedicated evaluation service receives the read-only holdout mount. The test image and privileged local source checkout include labels. Keep this directory out of product knowledge. For external benchmarking use a separate protected store.
