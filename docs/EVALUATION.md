# Measured results

## First runs with a real model

Recorded 2026-12-17 with `gemini-3.5-flash-lite`, the Docker stack and the demo application. These are single runs on a small page with two planted defects. They show that the parts work together, not how good the decisions are on other applications.

| Metric                       | Form test                                          | Journey                                    |
| ---------------------------- | -------------------------------------------------- | ------------------------------------------ |
| Run status                   | completed                                          | completed, goal reached                    |
| Planted defects found        | 2 of 2 (malformed email, seven-character password) | Not its purpose                            |
| False findings               | 0                                                  | 0                                          |
| Work done                    | 7 of 7 datasets: 5 passed, 2 failed                | 4 moves, then all 5 steps passed in replay |
| Model calls                  | 8                                                  | 6                                          |
| Tokens                       | 21,476                                             | 6,150                                      |
| Cost at the configured limit | $0.054                                             | $0.015                                     |
| Time                         | 33 seconds                                         | 12 seconds                                 |

The cost uses `GEMINI_MAX_TOKEN_RATE`, an upper limit for the price of a token. It is not the amount on the bill.

### Tests written by the model

Three requirements were given: a password needs eight characters, all fields are required, and registration should feel friendly. The drafts were approved and run on the demo application, where the first requirement is broken and the second one holds.

| Version of the rules for drafts                  | Result                                                                                   |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Before                                           | Wrong address; the sentence of the requirement expected as a message                     |
| Addresses and wording corrected                  | Passed although the password rule is broken: the expected word is always on the page     |
| "New text appears" replaces checks for page text | Right in 3 of 3 rounds: the first test failed, the second passed; about $0.003 per round |

The third requirement cannot be tested and was reported as such. The model still guesses the words of a message, so each draft names its guesses and waits for a person.

### Faults that only the real service showed

| Fault                                                                                 | Change                                                                      |
| ------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| Gemini 3 refuses `thinking_budget=0`, so the first form test and first journey failed | Each generation gets its own setting                                        |
| Gemini answered "high demand" (503) to 2 of 7 test requests                           | Up to three more attempts for a busy provider, each within the spending cap |
| A failed run said only `ModelError`                                                   | The run and the dashboard show the provider's reason                        |
| The journey form asked for more model calls and tokens than the API accepts           | The form uses the limits of the API                                         |

## Docker stack, extended backend

Recorded 2026-12-16 on Docker Desktop (engine 29.10.1) with PostgreSQL 17, Redis 7, Qdrant 1.20.1 and Playwright 1.66 Chromium. **No model was called.** Every run below that submits forms used a deterministic fixture planner that picks the next generated dataset. The outbox, dispatcher, Redis, Celery, PostgreSQL checkpoints and Chromium were real. These results measure execution, not the quality of autonomous decisions.

### Demo application

| Metric                                  | Observed result                                        |
| --------------------------------------- | ------------------------------------------------------ |
| Run status                              | completed                                              |
| Scenarios                               | 7: 5 passed, 2 failed                                  |
| Verified findings                       | 3                                                      |
| Planted defects found                   | 2 of 2 (malformed email, seven-character password)     |
| Other finding                           | Missing page `<title>`, confirmed in the demo source   |
| Generated regressions on the broken app | 2 of 2 failed as expected                              |
| Browser tool calls, including replay    | 78                                                     |
| Agent time                              | 18.8 seconds; 25.2 seconds in a second run with traces |
| Model calls / cost                      | 0 / $0                                                 |

Before the assertion fix in this release, the same application produced no findings, because native field validity was counted as a rejection even when the form ignored it.

### Run control

| Check                                     | Observed result                                                           |
| ----------------------------------------- | ------------------------------------------------------------------------- |
| Pause, then resume                        | Same 7 results as an uninterrupted run; none stale or repeated            |
| Resume with 35 of 60 seconds already used | Completed at 48.3 seconds                                                 |
| Cancel while running                      | `cancelled` after 6.4 seconds                                             |
| Cancel while paused                       | `cancelled`; a later resume returns 409                                   |
| Worker container killed during a run      | `interrupted` after 30.6 seconds; not replayed after the worker restarted |
| Next run on the restarted worker          | Completed                                                                 |

### Failure handling

Run on the host with Chromium and a local fixture server.

| Injected failure                    | Observed result                                                 |
| ----------------------------------- | --------------------------------------------------------------- |
| Malformed planner output once       | Retried; run completed                                          |
| Malformed planner output every time | `failed` with the reason                                        |
| Planner invents a dataset           | Rejected; `failed`                                              |
| Browser closed before submission    | Relaunched; scenario restarted                                  |
| Browser closed after submission     | `uncertain`; not replayed                                       |
| Application stops responding        | Two scenarios `blocked`; run `failed` with earlier results kept |
| Application never shows a result    | Stopped after repeated equivalent results, 6 of 8 scenarios     |
| Tool budget too small               | `budget_exhausted`                                              |
| Knowledge service unavailable       | Recorded; run completed                                         |

### Access, storage and isolation

- A second user received 404 from all 24 project and run operations tried against the first user's resources. Operator-only actions returned 403, and a revoked token returned 401. Checked on PostgreSQL.
- Twelve simultaneous run requests with a limit of two created exactly two runs.
- Migrations applied from empty, downgraded from 006 to 005, and upgraded again. The existing database upgraded from 005 to 006 with its projects and runs kept.
- Retention removed only the files of a finished run older than the limit.
- A saved browser session was unreadable on disk, loaded with its key, and was refused with another key.
- Knowledge search returned the relevant text for its own project and nothing for another project.
- The demo container could not open a connection to PostgreSQL, Redis, Qdrant, the API, the host or the internet.

### Fixture site

A separate local site with planted defects was used during development: the read-only audit verified 9 distinct findings on 8 pages, all of them planted, correct forms produced no findings, and a page that redirected to another port never reached it. The defects and the detection code were written together, so this shows that the checks work, not how often they succeed on unfamiliar applications.

### Later additions

Checked with fixture sites that contain a planted defect, and a correct version of the dropdown and multi-step forms.

| Feature                                | Observed result                                                                                                                                                                                                       |
| -------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Custom dropdowns                       | Options read; unenforced required dropdown found; correct form had no findings                                                                                                                                        |
| Steps created on demand, with a review | Second step discovered; its email defect found; correct form had no findings                                                                                                                                          |
| Same-origin iframe                     | Embedded form tested; its length defect found                                                                                                                                                                         |
| Writes during discovery                | 0 on every fixture page                                                                                                                                                                                               |
| Saved login                            | Form seen only with the session; its defect found; the cookie value appeared in no report, event, planner input or artifact                                                                                           |
| Sign-in before a run                   | On a local site that signs people in at another address, with a box to tick: signed in from the run page, then 3 pages behind the login tested; the password was not in the results and the login was gone afterwards |
| Live browser                           | Form test showed 20 different pictures, journey 13                                                                                                                                                                    |
| Expired, replaced and revoked tokens   | 401                                                                                                                                                                                                                   |
| Request limit of 5                     | Sixth request returned 429; another caller was not affected                                                                                                                                                           |
| Two workers, four demo runs            | All completed with identical results; 39 seconds in total, against 65 seconds of run time                                                                                                                             |
| Project deletion                       | Rows, checkpoints, vectors, files and sessions removed; another project unchanged                                                                                                                                     |

For the regressions generated here, each failed as expected on its defect. Runs with a saved login do not generate regressions, because the test would have to contain the session.

### Static checks

Ruff, Pyright, Biome and the web TypeScript check pass. The generated API contract matches the server. **The Python test suite was not run for this release.** At least two tests, in `tests/test_browser_agent.py` and `tests/test_pause_resume.py`, describe earlier behavior and are expected to fail until they are updated.

# First milestone (historical)

The results below were recorded earlier the same day, before the backend was extended. They do not describe the current code.

Recorded 2026-12-16 on Windows, Python 3.12.13, Playwright 1.66.0 Chromium, Next.js 16.5.1. Dependency resolutions are locked in the repository.

## Test suite

`pytest -q --basetemp=artifacts/pytest-final -p no:cacheprovider --junitxml=artifacts/test-results.xml` completed with **22 passed in 28.93 seconds**.

Covered: API token enforcement; project/run persistence using a test-only SQLite database; queue dispatch via a test double; cancellation; SSE event cursor replay; URL scope rejection; explicit local-mode requirement; shared tool budget exhaustion; reproducible Faker data over 100 Hypothesis examples; real-browser form discovery and execution; independent reproduction; invalid planner action rejection; permission-denied execution; and cross-origin fetch blocking.

The broken control fixture yielded two verified UI validation findings. The fixed control fixture yielded zero findings. Both generated regressions exited with an assertion failure on the broken fixture and succeeded against the fixed fixture. This small control set is not a general precision/recall benchmark.

## Real Next.js demo, fixture planner

`infrastructure/scripts/evaluate_local.py` used real Chromium against the built Next.js demo. It used an explicitly labeled deterministic fixture planner, **not Gemini**. The planner knew no selectors or hidden defects; it simply selected the next generated dataset. Field discovery, data generation, execution, observation, and replay used actual page state.

| Metric                                                        | Observed result               |
| ------------------------------------------------------------- | ----------------------------- |
| Run status                                                    | completed                     |
| Generated/executed scenarios                                  | 6                             |
| Reproduced findings                                           | 2                             |
| Browser tool calls, including replay                          | 58                            |
| Agent elapsed time, excluding subsequent regression processes | 3.62 seconds                  |
| Model calls / tokens                                          | 0 / 0                         |
| Provider cost                                                 | $0 (no calls)                 |
| Generated regression results on broken demo                   | 2 expected assertion failures |

Observed defects: the application accepts malformed email input despite `type=email`, and accepts a seven-character password despite `minlength=8`. Each finding has initial and independent-replay screenshots plus a generated regression. Raw evidence is in `artifacts/local-fixture-evaluation/report.json`, `events.json`, PNGs and Python tests.

## Product checks

- Ruff check and Python type checking passed.
- TypeScript checking passed for both applications.
- Both production builds passed with Next.js worker threads and the API-based TypeScript checker. The default CLI checker hit `spawn EPERM` in the restricted Windows session; no type check was skipped.
- Real-browser UI smoke passed: empty state, token connection, new-run dialog, explicit consent default, mobile overflow, and no page errors. API responses in this UI smoke are labeled test fixtures.
- Biome checks passed with CSS specificity/reduced-motion style warnings; these are not runtime failures.

## Unverified and limitations at that time

No Gemini API call occurred. Real autonomous planning quality, model token usage, USD cost estimates, and provider-failure recovery are unmeasured. Docker engine access was denied, so production PostgreSQL/Redis/Celery/checkpointer behavior was not validated. UI events were not driven by a real model-backed worker in this session.

The corpus is intentionally small. No claims of general application coverage, prompt-injection immunity, production security, or production readiness are made. Unavailable services and unimplemented features are tracked in `PROGRESS.md`.
