# BugPilot Eval

Run the signed-in acceptance trial with Chromium available in PLAYWRIGHT_BROWSERS_PATH. The trial uses disposable Staff accounts and stores navigation, facts, screenshots and a verified finding in the chosen directory. Use a fresh directory for each run.

```sh
bugpilot eval employee --directory artifacts/employee
bugpilot eval judge --directory artifacts/employee --budget 0.025
bugpilot eval calibrate --report artifacts/employee/judge.json --ratings artifacts/employee/review.csv
```

For calibration, use the actual review CSV generated with a digest in its name. The example assumes a reviewed copy named review.csv. A human should score the report before opening judge.json. See EVAL_RUBRICS.md. Missing ratings block calibration.

The Compose evaluator consumes the evaluations queue. It has no target network, model keys or session mount. API and ordinary browser workers cannot read the holdout file. Development retrieval trials use batches of up to five queries, rotate document order and run three trials. The first ten queries therefore require six successful model calls.

The CI workflow runs smoke checks on pushes and pull requests. Scheduled runs include validation. Manual workflow dispatch includes holdout. Reports are retained for 30 days. Remote CI execution has not been verified.

Run from the uv workspace. The CLI imports the evaluation package locally. Standalone CLI installs need the workspace packages for this command.

```sh
bugpilot eval validate --dataset all
bugpilot eval run --dataset all --output candidate.json
bugpilot eval compare --baseline baseline.json --candidate candidate.json
bugpilot eval gate --run candidate.json
bugpilot eval export --run candidate.json --format junit --output eval.xml
bugpilot eval run --mode end-to-end --output staff.json
bugpilot eval run --mode live --budget 0.035 --limit 5 --output live.json
bugpilot eval run --mode replay --limit 5 --recording live.json
```

`--dataset rag` measures the document search with the real embedding model: whether the right passage is found and comes first, whether questions without an answer are refused, whether another project's text ever appears, and how it does without vectors. It needs no key and no network once the model is in FASTEMBED_CACHE_PATH. See RAG_ARCHITECTURE.md.

Deterministic checks use production functions. The end-to-end mode creates a disposable Staff instance and runs the browser graph. Live mode calls the configured provider on development retrieval choices three times each. Replay regrades saved document choices against the same dataset digest. Credentials stay in local settings. Only live mode bills a provider. A blocked trial is incomplete.

The dashboard under Test → Evaluations runs deterministic checks through Celery. Redis retains up to 50 reports per project and expires history after seven days of inactivity. Cancellation prevents later result publication. A running component may finish before its result is discarded.

Exit 0 means the requested check passed, 1 means failed, 2 means invalid input or a blocked trial. A component gate does not authorize release. See EVAL_RUBRICS.md and BENCHMARK_RESULTS.md.
