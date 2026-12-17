# Implementation report

> History until 2026-12-16. The current state is in [FEATURE_MATRIX.md](FEATURE_MATRIX.md), and the next steps are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

Status: **the backend runs and is verified in local Docker; the full REQ.md remains in progress.**

## Delivered

- **Exploration:** pages, same-origin iframes, tabs, menus, dialogs, disclosures, custom dropdowns, pop-up tabs and multi-step forms, recorded as an application map.
- **Testing:** seeded datasets, controlled scenarios, independent replay, screenshots, optional traces, and regressions that are executed once.
- **Audits:** accessibility, responsive layout, links, controls and runtime errors.
- **Reliability:** budgets, repeated-action and no-progress limits, failure classes, browser relaunch, pause, resume, cancel, and worker-loss detection.
- **Platform:** FastAPI with per-user project ownership, expiring tokens, request limits and project deletion, Celery worker, transactional dispatcher, PostgreSQL checkpoints, Qdrant retrieval, encrypted browser sessions, GitHub approval flow, metrics, JSON logs and artifact retention.

## Defects fixed in this release

| Defect                                                                     | Effect                                                    |
| -------------------------------------------------------------------------- | --------------------------------------------------------- |
| Native field validity counted as a rejection even when the form ignored it | Both planted demo defects were reported as passed         |
| Read-only runs lost their stop reason                                      | Reported `completed` instead of `completed_read_only`     |
| Discovered forms were not restored on resume                               | The first scenario after a resume was always stale        |
| Elapsed time was subtracted twice on resume                                | A run paused late ended at once with `budget_exhausted`   |
| The session volume belonged to root                                        | Saving a browser session failed                           |
| The Qdrant server was several versions older than its client               | Unsupported combination                                   |
| The embedding model was downloaded during the first run                    | Used run time and required internet access                |
| An inconclusive result in a new state reset the no-progress counter        | Runs against an unresponsive form did not stop early      |
| Runs that stopped on repeated failures or an invalid planner action        | Reported `completed`; they now report `failed`            |
| The tested application could reach every published service                 | It could connect to PostgreSQL, Redis, Qdrant and the API |

The last three were found by the live checks in [EVALUATION.md](EVALUATION.md).

## Not verified

- At the time of this report no Gemini call had been made. The first real runs followed on 2026-12-17; see [EVALUATION.md](EVALUATION.md).
- The Python test suite was not run or updated for this release, and some tests describe earlier behavior.
- No GitHub issue has been created. Saved-login runs were checked against a fixture site only.
- The dashboard was rebuilt and checked by hand after this report; see [FRONTEND.md](FRONTEND.md). It has no automated tests.

See [PROGRESS.md](PROGRESS.md), [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) and [SECURITY.md](../SECURITY.md). No public deployment or paid API call was performed.
