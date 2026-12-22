# Testing

## Local P0 acceptance

Set PLAYWRIGHT_BROWSERS_PATH to the installed browser directory. From the workspace root run the following with the local API and dashboard up. The dashboard check signs in with BUGPILOT_EMAIL and BUGPILOT_PASSWORD, or asks for them, restricts browser traffic to the dashboard, selects Demo by name and URL, and copies one existing finding prompt and plays the video of a defect. BUGPILOT_WEB_URL and BUGPILOT_API_URL choose another local installation. Copying can record a prompt version. The employee benchmark starts its own disposable server.

```sh
python infrastructure/scripts/check_demo_dashboard.py
bugpilot eval employee --directory artifacts/employee
docker compose run --rm --build tests pytest tests/integration/test_recovery.py tests/test_pause_resume.py tests/test_lifecycle.py tests/test_workflows.py tests/test_eval_rubrics.py tests/test_evaluations.py tests/test_eval_services.py tests/test_navigation.py -v --tb=short -p no:cacheprovider
```

The recovery integration test uses the isolated PostgreSQL test schema. It kills only a child worker created by the test. A temporary contact registry records the write independently. The test expires the lease, runs the actual reconciliation logic, starts the queued generation and verifies there was no identical second POST.

## V3 verification

Run docker compose run --rm --build tests pytest -v --tb=short -p no:cacheprovider. PostgreSQL fixtures isolate checkpoint tables using search_path. Use the same fixture URL for Store and Settings. The Staff clean build must retain original records and produce no findings. See TEST_DATA_STRATEGY.md and BENCHMARK_RESULTS.md.

In a target Git checkout, tag approved tests with path:src/cart/* style globs and use bugpilot test PROJECT --changed-since REV. This compares tracked files against REV and includes untracked files. Untagged tests run for any change. No affected cases returns exit 3. Import JSON with bugpilot import-tests PROJECT FILE and review drafts before approval.

## Run the tests

```powershell
docker compose run --rm --build tests          # every Python test on Linux with PostgreSQL and Redis
pnpm --filter @bugpilot/web test               # frontend logic
pnpm lint; pnpm typecheck; pnpm build
```

On Windows without Docker, tests that need PostgreSQL or Redis are skipped:

```powershell
$env:PYTHONUTF8=1
$env:PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/browsers"
uv run pytest -q -p no:cacheprovider
```

CI runs the same on every push. It also fails when the generated API types are out of date.

## What is covered

| File                                        | Covers                                                                                   |
| ------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `test_browser_agent.py`                     | Scan and form testing in real Chromium against a faulty and a corrected site             |
| `test_saved_tests.py`                       | Repeating failures, healing, API chains, pictures, parallel tests, budget, pause, export |
| `test_evidence.py`                          | Video and logs, fixtures, logins, one-time codes, speed, skipped paths, journeys         |
| `test_whole_site.py`, `test_workflows.py`   | Full website test, one flow at a time, stopping at a flow that cannot be finished        |
| `test_recordings.py`                        | Videos of defects in the database, range requests, deletion, limits                      |
| `test_fixing.py`                            | Prompts for findings and for failing tests                                               |
| `test_accounts.py`                          | Email and password, links, tokens for tools, encrypted keys                              |
| `test_retrieval.py`                         | Splitting, ranking, refusing, isolation of projects                                      |
| `test_automation.py`                        | Quality gate, schedules, notifications, command line, GitHub comment, MCP                |
| `test_understanding.py`                     | Documents, requirements, source code, map, AI providers, drafts                          |
| `test_workspaces.py`                        | Permission of every changing route, roles, invitations, spending limits, isolation       |
| `test_contracts.py`, `test_assertions.py`   | OpenAPI import, schema checks, breaking changes                                          |
| `test_lifecycle.py`, `test_pause_resume.py` | Dispatch, duplicate delivery, worker loss, checkpoints                                   |
| `test_security.py`, `test_approvals.py`     | Addresses that are refused, approval of GitHub issues                                    |
| `tests/integration`                         | PostgreSQL, Redis and Celery together                                                    |
| `apps/web/tests`                            | Addresses, outcomes, schedules in words, roles, the proxy to the API                     |

Browser tests use real Chromium and small local sites. AI providers, GitHub, Slack and Mailpit are replaced by local stand-ins, so these tests prove BugPilot's side of the exchange and not that the real service accepts it.

## Not covered by automated tests

- Most of the dashboard in a browser. `check_demo_dashboard.py` checks the main pages; the rest is looked at during development.
- Load, long runs and many workers.
- GitHub, Slack, Mailpit and AI providers other than Gemini. Gemini was checked by hand; see [EVALUATION.md](EVALUATION.md).
- Browsers other than Chromium.

Last full run, 2026-12-22, on Linux with PostgreSQL and Redis: 223 of 224 Python tests passed. The other one imported a file in a way that only worked on Windows. It was corrected and passed when repeated, together with the tests of what changed afterwards. 45 frontend tests passed.

The suite takes about 10 minutes in three parallel parts, and three times as long in one. Two tests need most of it: the Staff application with planted defects, and the one without. Give each its own part.

The state of each feature is in [FEATURE_MATRIX.md](FEATURE_MATRIX.md).
