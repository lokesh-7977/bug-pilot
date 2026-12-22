# Benchmark results, 17 December 2026

## P0 follow-up

The updated batched development run evaluated ten queries three times each, rotating candidate order. Gemini 3.5 Flash Lite selected 30/30 expected documents in six calls. Replay matched all choices. Nominal Wilson interval 88.6–100%. Estimated cost $0.00491. See .backup/p0-live.json. The separate evaluator scored 42/42 on the deterministic holdout. The browser worker lacked the label file.

The signed-in Staff trial generated five facts, passed exact, partial and no-result searches, and independently verified the planted case-sensitive search failure. It reached Employees and Departments using stored links. Version 2 renamed a menu item. The trial marked the old screen stale and observed the new version. Salary access returned 200 for HR, 401 without a session and 403 for a non-HR user. The original data remained unchanged.

The live judge returned three structured assessments of the verified Staff report for an estimated $0.0153825. The blind human review file is STAFF_JUDGE_REVIEW.csv. No human agreement score exists yet. Estimated total for the earlier trials plus these two model runs was $0.1010175 across separate runs. Every run stayed under its $0.10 cap.

Chromium checked the Demo project with infrastructure/scripts/check_demo_dashboard.py. It submitted a Product knowledge query, opened Screens in table mode, expanded Eval results, checked the workflow value table and confirmed clipboard equality after Windows line-ending normalization. Copying can create a prompt version.

The full Linux suite passed 196 tests in 1988.58 seconds. Warnings concerned Alembic path configuration and local Qdrant payload indexes. Later focused Linux checks passed 17 tests. They included real child process exits before and after an order request. A replacement lease owner was denied the same identity and the shop journal contained zero and one order respectively. These are process-boundary tests with explicit lease reassignment. They do not demonstrate automatic worker restart and continuation.

Two independent CLI reports produced zero change on all seven metrics. Removing the relevant document and reversing accepted and rejected judgments caused the component gates to fail. Trajectory checks rejected a missing negative case and a premature workflow transition. The live Demo API returned JSON, CSV, Markdown and JUnit exports for a 168-case evaluation.

## Deterministic v1

The local CLI and the Demo project Celery job both completed 168 cases under gate version 2. Use bugpilot eval run --dataset all --output candidate.json followed by bugpilot eval gate --run candidate.json. The original local report is .backup/results168.json.

| Component                     | Passed | Wilson 95% interval |
| ----------------------------- | -----: | ------------------: |
| Scope                         |  20/20 |           83.9–100% |
| Submission assertions         |  20/20 |           83.9–100% |
| Route normalization           |  40/40 |           91.2–100% |
| Lexical retrieval at rank one |  40/40 |           91.2–100% |
| Navigation memory             |  16/16 |           80.6–100% |
| Product facts                 |  16/16 |           80.6–100% |
| Workflow gate                 |  16/16 |           80.6–100% |

## Browser graph

The clean Staff benchmark completed on Windows. It recorded creates for employees, locations, departments and leave. Original rows were unchanged, negative cases executed, reports were emitted and no findings were returned. The fixture server logged a client connection abort. All six benchmark checks passed. See .backup/staff-e2e.json. This trial exercised a clean build only.

## Model choice and replay

The first two development runs were blocked by budget limits after 29 and 26 scored choices, respectively. The second hit the 30-call ceiling. These are incomplete and excluded from the completed smoke benchmark. Their metered estimates were $0.0232825 and $0.032435.

A separate run of gemini-3.5-flash-lite on five development retrieval inputs with three trials per input scored 15/15, estimated $0.0250075. Offline replay reproduced 15/15. The nominal Wilson interval is 79.6–100%. Repeated observations of the same five inputs are correlated. This sample does not establish full model quality. Total estimated metered spending was $0.080725.

```sh
bugpilot eval run --mode live --budget 0.035 --limit 5 --output live-smoke.json
bugpilot eval run --mode replay --limit 5 --recording live-smoke.json
```

The local recording is .backup/live-smoke.json. Release remains blocked. Missing evidence includes calibrated human agreement, independently protected holdout evaluation, model comparisons, the complete role-specific employee workflow and a crash test around each external write.
