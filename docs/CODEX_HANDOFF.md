# Handoff: finish BugPilot Master Spec V3

## State on 22 December 2026

The local stack runs the current source, and the database is at migration 020. All 3 projects, 18 runs and 75 findings are still there. The backup from before is `.backup/before-deploy-2026-12-22.dump`.

- People sign in with an email address and a password. The operator account does not exist yet: its owner creates it on `/setup`. Access tokens are only for tools.
- `.env` holds no key of a service any more. The Gemini key was moved into the database, encrypted with `SESSION_STATE_ENCRYPTION_KEY`, and the free check with the provider passed.
- See "22 December" in IMPLEMENTATION_PLAN.md for the other changes, and TESTING.md for the last full run.

Open: a run of the new version on an application that BugPilot does not know, GitHub and Slack with real accounts, a paid run with the moved key, and the human calibration described below.

## P0 update at 21:07 IST on 17 December 2026

The four high-priority workstreams are documented in BENCHMARK_RESULTS.md. Local API, browser worker, dispatcher and dedicated evaluator were rebuilt with no active runs. Holdout labels are mounted read-only only on the evaluator in the running stack. The original source copy for this phase is .backup/pre-p0.tgz.

Chromium acceptance passed using infrastructure/scripts/check_demo_dashboard.py on Demo. Copying the displayed text can save a prompt version. Signed-in Staff testing passed including verification, remembered navigation to Departments, version change and access isolation. Use bugpilot eval employee --directory artifacts/employee to repeat the latter locally.

The latest focused Linux run passed 40 tests, including an isolated worker killed during a POST and recovery from a PostgreSQL checkpoint. This covers deterministic whole-site runs after a checkpoint is armed. Unknown submissions stay inconclusive and require review. The scheduler will not automatically restart unrelated saved-test or AI journey runs.

The 30-choice live retrieval trial and its replay passed. The live judge scored a verified synthetic report. Human calibration remains pending. Review docs/STAFF_JUDGE_REVIEW.csv independently using docs/EVAL_RUBRICS.md. The matching command is bugpilot eval calibrate --report .backup/staff-login/judge.json --ratings docs/STAFF_JUDGE_REVIEW.csv. No approval or human labels are inferred. The wider V3 release is still blocked.

## Earlier local status at 20:45 IST on 17 December 2026

This section supersedes the original snapshot below. Source and PostgreSQL archives are in .backup. The local stack was upgraded from 012 to 017 after verifying idle status. All 15 existing runs, 74 findings and both real ERP projects remained immediately after migration. No ERP scan was launched. The dashboard was rebuilt and restarted. Two new Demo scans completed. The second recorded 16 case rows and four findings. Demo navigation, product facts, retrieval, workflow cases and Fix prompt draft were checked through the API. No browser was available for dashboard interaction.

The full Linux run in .backup/linux-final.txt passed 196 tests with two warnings in 33 minutes 8 seconds. Later changes have focused coverage, including 17 Linux tests in .backup/linux-crash.txt, 31 local tests in .backup/focused-final.txt and seven scoring tests after adding evidence mutations. Frontend tests passed 45/45. These runs overlap. A full run of the final source including every later addition is still due.

See BENCHMARK_RESULTS.md for actual evaluation evidence. The API served all four export types and Celery completed the 168-case benchmark twice. See FEATURE_MATRIX.md and IMPLEMENTATION_PLAN.md for the remaining work. Prioritize dashboard interaction, the signed-in Staff walkthrough, explicit crash reconciliation, protected holdout and calibrated judge verification. Do not treat smoke results as release approval.

## Original handoff retained for history

Written 2026-12-17, 19:05 IST. The folder is **not a git repository**, so there is no diff and no undo. Make a copy before large changes.

## The task

Implement the whole of `BUGPILOT_MASTER_SPEC_V3.md` in this repository. Extend what exists and keep all features and data. Most of §2 to §11 and §15 is written. What is left is: go live, BugPilot Eval (§14 and §15.10), a few gaps, and the documents.

BugPilot is an autonomous QA tool: it opens a web app in a real browser, fills in and sends forms, tests searches, verifies each defect again, and reports it.

## State

**None of the V3 work is live.** The running containers and the dashboard are the version from before V3. The real database is at migration 012, the code at 017.

| Part                                                                     | Code                                      | Proof so far                                                                                                               |
| ------------------------------------------------------------------------ | ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Form engine, search tests, one workflow at a time with a completion gate | Done                                      | Staff practice app: 10 of 10 planted-defect tests passed on Windows. A run by hand on the correct build gave 0 findings    |
| Fix with AI, finding stages, `bugpilot fix`, MCP `submit_fix`            | Done                                      | `test_fixing.py` passed                                                                                                    |
| Navigation memory, Screens tab, "Now" strip                              | Done                                      | `test_navigation.py` passed                                                                                                |
| Product knowledge backend                                                | Done                                      | `test_product.py` passed                                                                                                   |
| Product knowledge tab and "Look something up"                            | Written                                   | Type check and lint only. **Never opened in a browser**                                                                    |
| Hybrid retrieval (vectors + BM25 + exact names, RRF, citations)          | Done                                      | `test_retrieval.py` passed with a stand-in embedder and in-memory Qdrant. **Not yet tried with the real model and server** |
| Migrations 013 to 017                                                    | Done                                      | Upgraded, downgraded to 012 and upgraded again on a copy of the real database. All 15 runs and 74 findings were kept       |
| Full Linux suite, 191 tests                                              | Ended 19:33 IST: 189 passed, **2 failed** | See step 1                                                                                                                 |

`test_whole_site.py`, `test_browser_agent.py`, `test_saved_tests.py` and `test_pause_resume.py` passed on Linux with the V3 code.

## Do this next, in order

### 1. Linux suite

Added after the first run ended. Two failures:

| Test                                                                          | Cause                                                                                                                                                                                                    | State at 19:40 IST                                                                                       |
| ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `test_staff_app.py::test_the_correct_build_is_clean`                          | A form that is skipped from the start had an empty coverage table                                                                                                                                        | `form_workflow` in `workflows.py` was changed at 19:34 and now fills it. Not yet confirmed by a full run |
| `test_workflows.py::test_the_value_table_can_be_searched_sorted_and_exported` | A fault of the test: its `store` fixture builds `Settings` without `database_url`, so `delete_project` connects to `localhost:5432`. On Windows that is the real database, where the test passes by luck | Open. Add `database_url=database_url` to `Settings(...)` in the fixture                                  |

The log of the current run is `linux-L.txt`, in a temporary folder on the machine it ran on. To run it again:

```bash
docker compose run --rm --build tests pytest -v --tb=short -p no:cacheprovider > linux.txt 2>&1
```

Read the output, not only the exit code. Fix causes, do not skip tests.

### 2. Go live

1. Check that no run is active: `select id, status from runs` in the `bugpilot` database. `docker compose up` restarts the worker.
2. Back up: `docker compose exec -T postgres pg_dump -U bugpilot -Fc bugpilot > backup.dump`
3. `docker compose build api && docker compose up -d`. One image serves api, worker, dispatcher and migrate. The `migrate` service applies 013 to 017.
4. `cd apps/web && node_modules/.bin/vite build`
5. Restart the dashboard on port 3000. It was started by the Claude Code session and ends with it.

   ```bash
   cd apps/web && node_modules/.bin/srvx serve --prod --host 127.0.0.1 --port 3000 --static ../client dist/server/server.js
   ```
6. Check on the demo site only (project "Demo", http://localhost:3001): a Full website test, Workflows tab and value table, Screens, Product knowledge, "Look something up", Fix with AI and its copy button.
7. Tell the user it is live, and that they should start a **new** Full website test. "Run again" repeats the old settings.

### 3. BugPilot Eval, the largest part left (§14, §15.10)

Only the practice application exists: `evals/src/bugpilot_evals/apps/base.py` (a small web server that records each change) and `staff.py` (23 named defects that can be switched on, correct without them). Missing: everything else. A layout that fits this repository:

- `schema.py`, `datasets/{development,validation,holdout,adversarial}/*.jsonl`. At least 100 labelled cases, at least 30 of them known-correct and 30 negative or boundary. Labels must be written independently of what the code returns. Keep the files inside the Python package, because only the package reaches the worker image.
- Adapters that call the production code, not a copy of it: `requirements.extract`, `product.derive`, `knowledge.retrieve`, `data.generate`, `assertions.judge_submission`, `search.SearchTests`, `agent.run_agent`, `navigation.place_from`, `workflows.gate`, `security.check_url` and `hide_secrets`, `fix_prompt.build`.
- Metrics with numerator, denominator and confidence interval. No denominator means "not available", never 100 %. `retrieval.py` already has Recall@K, precision, MRR and nDCG.
- Modes: replay, deterministic CI, live model, end-to-end. Label results by mode. A mock result is never a live result.
- Gates in a versioned file, model judge with abstention and calibration, CLI `bugpilot eval run|compare|gate`, API, Celery job, dashboard section, and CI.
- More practice apps: shop, signed-in SaaS, API service.
- Show that degraded retrieval, wrong assertions, skipped negative tests and leaving a workflow too early each fail their evaluation.

### 4. Gaps

- A ledger of side effects, so that a worker crash just before or after a write never repeats it (§3, §15.6).
- Status of the fix prompt in the completion gate (§3).
- Tests chosen by changed files in Git, importing existing tests, links to other sites (§2).
- Go through F01 to F39 in §2 and the demonstrations in §15.11 one by one. The list above is from memory of the work, not from a complete audit.

### 5. Documents

Update `FEATURE_MATRIX.md` (by F01 to F39, with the statuses of the spec), `IMPLEMENTATION_PLAN.md` (the ledger; it still describes slices A to F), `ARCHITECTURE.md`, `SECURITY.md`, `API.md`, `TESTING.md`, `DEPLOYMENT.md`. Still to write: `LANGGRAPH_WORKFLOWS.md`, `RAG_ARCHITECTURE.md`, `TEST_DATA_STRATEGY.md`, `EVAL_FRAMEWORK.md`, `EVAL_DATASETS.md`, `EVAL_RUBRICS.md`, `BENCHMARK_RESULTS.md`.

## What the user decided

- No mocks, placeholders or invented results in the product. Say honestly what failed or was not run.
- FastAPI and LangGraph backend. No Vercel AI SDK. TanStack Start frontend.
- BugPilot may open any site (`ALLOWED_ORIGINS=*`).
- Full website test must really fill in and submit forms, go through every page, and show a pointer where it clicks.
- The spec asks for decisions to be made without asking, except for credentials, destructive changes, outside permissions and real blockers.

## Limits that were kept so far

- Two projects point to the user's real ERP. Their names and address are left out because this repository is public; ask the user which ones they are. Do not delete them or their runs, and do not start runs there. The user starts those.
- `.env` holds real keys. Never print it or put a key into chat, logs or documents.
- AI spending was kept to $0.10 per run. The model is `gemini-3.5-flash-lite`. A Full website test needs no model.
- No public deployment, commit or push was asked for.

Waiting for the user, not blocking: a GitHub token and a Slack webhook address, both in `.env`.

## How to work here

Windows 11 with Git Bash, Docker Desktop, a uv workspace in `.venv`, and pnpm with Turborepo.

```bash
export PYTHONUTF8=1 PLAYWRIGHT_BROWSERS_PATH="$(cygpath -m "$PWD")/.cache/browsers"
.venv/Scripts/ruff check . ; .venv/Scripts/pyright
.venv/Scripts/python -m pytest -q --tb=short -p no:cacheprovider tests/test_workflows.py

# After a change of the API or its models
.venv/Scripts/python infrastructure/scripts/export_openapi.py
cd apps/web
node_modules/.bin/openapi-typescript generated/openapi.json -o generated/api.d.ts
../../node_modules/.bin/biome check --write src tests
node_modules/.bin/tsc --noEmit ; node_modules/.bin/vitest run
```

When this was written, ruff, pyright, biome and tsc were clean and the 45 frontend tests passed.

| Rule                                                               | Why                                                                                              |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| A new table goes into `deletion.py`                                | Otherwise deleting a project fails or leaves data                                                |
| A new API function that changes something goes into `access.NEEDS` | It decides which role may call it                                                                |
| Next migration is 021. Compare the model with a migrated database  | SQLite tests do not see a constraint that only exists in PostgreSQL. This hid a real defect once |
| `knowledge_chunks` holds documents and derived records             | Filter by `kind == "document"` for real documents                                                |
| Product facts from a model or a guess stay `inferred`              | Only a person or an accepted requirement makes them `approved`                                   |
| A suspected defect is repeated before it is called verified        | `classify_reproduction` in `findings.py`                                                         |

## Where things are

| Topic                        | Files in `packages/core/src/bugpilot_core` unless noted                 |
| ---------------------------- | ----------------------------------------------------------------------- |
| LangGraph run                | `agent.py`, `browser.py`, `page_scripts.py`                             |
| Workflows, value table, gate | `workflows.py`, `workflow_store.py`                                     |
| Test values and oracles      | `data.py`, `assertions.py`, `search.py`, `findings.py`, `regression.py` |
| Fix with AI                  | `fix_prompt.py`, `apps/api/src/bugpilot_api/fixing.py`                  |
| Navigation memory            | `navigation.py`, `navigation_store.py`                                  |
| Product knowledge            | `product.py`, `product_store.py`, `limits.py`                           |
| Retrieval                    | `retrieval.py`, `knowledge.py`, `knowledge_records.py`                  |
| Worker                       | `apps/worker/src/bugpilot_worker/main.py`                               |
| Dashboard                    | `apps/web/src/features/{runs,navigation,product,findings}`              |
