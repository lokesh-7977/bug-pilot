# Implementation plan

## 22 December

| Change                                                                                  | Where                                         |
| --------------------------------------------------------------------------------------- | --------------------------------------------- |
| Sign-in with email and password. Tokens only for tools                                  | `accounts.py`, migration 018                  |
| Keys entered in the dashboard, encrypted in the database, none in `.env`                | `connections.py`, migration 018               |
| Search by words, names and meaning; refuses questions without an answer; own evaluation | `retrieval.py`, `evals/.../rag`               |
| One flow at a time; the run stops at a flow that cannot be finished                     | `workflows.py`, `agent.py`                    |
| Video of each visible defect, in the database                                           | `recordings.py`, migration 019                |
| Prompts for failing tests                                                               | `test_prompt.py`                              |
| Faster page waiting, run lists and Windows worker                                       | `browser.py`, migration 020, `checkpoints.py` |

## 17 December V3 ledger

1. Local upgrade completed through 017. The Demo dashboard passed a real Chromium check covering search, Screens, evaluations, workflow rows and clipboard content.
2. The isolated evaluator ran the holdout. Live retrieval, replay and a judge trial completed. Human calibration and release approval remain open. See BENCHMARK_RESULTS.md.
3. The whole-site graph resumes from a synchronous checkpoint after worker loss. The Linux test kills a worker during an actual POST. Unknown writes require target review. Arbitrary journeys and saved-test batches do not resume automatically.
4. CLI import and Git selection added. External link checks need explicit operator configuration. See FEATURE_MATRIX.md for F01–F39.
5. Staff HR login, search, independent verification, remembered routes, changed menus and role isolation passed. Forced worker loss was exercised separately against a disposable contact registry.

## Earlier implementation history

The platform specification was built in slices. Each one ended with migrations, tests, a deployment to the local stack and a check in a browser.

| Slice | Contents                                                                                                   | State |
| ----- | ---------------------------------------------------------------------------------------------------------- | ----- |
| A     | Saved tests, versions, suites, environments, API tests, contracts, findings across runs, healing, pictures | Done  |
| B     | Schedules, notifications, quality gate, command line, CI examples, GitHub comment, MCP                     | Done  |
| C     | Documents, requirements, source code, application map, coverage, drafts, several AI providers              | Done  |
| D     | Workspaces, roles, invitations, limits, audit log                                                          | Done  |
| E     | Video and logs, fixtures, logins, one-time codes, more fields, speed, journeys, parallel page checks       | Done  |
| F     | Kinds of run, scan from an address, skipped paths, Test suites, Integrations, system state, frontend tests | Done  |

## Next, in this order

1. **AI with a real provider.** Run a form scan, a journey and a draft plan on the demo. Record validity, cost and false positives in [EVALUATION.md](EVALUATION.md).
2. **GitHub with a real token.** Issue, check, comment, private repository.
3. **Separate browser.** Run Chromium in a container of its own that holds no secrets, with limited network access. This blocks every hosted installation.
4. **Operations.** Backups with a tested restore, tracing, alerts, shared storage for files, load tests.
5. **Gaps in the modules.** GraphQL, links to other sites, choosing tests by changed files, importing tests, likely cause in the source code.

## Decisions

| Decision                                            | Reason                                                                                            |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| Keys are entered in the dashboard, stored encrypted | Nobody has to edit a file on the server. No request returns a saved key, only its last characters |
| Scans and tests work without AI                     | A first result must not need a key or cost money                                                  |
| Fixtures are saved tests, not code                  | Custom code would need a sandbox that does not exist yet                                          |
| A journey ends as a draft                           | A model must not approve its own work                                                             |
| Approvals appear in the menu only while one waits   | Most installations do not use them                                                                |
| TanStack Start instead of Next.js                   | Chosen by the project owner on 2026-12-16                                                         |
