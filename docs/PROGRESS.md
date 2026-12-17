# Implementation progress

> History until 2026-12-16. The current state is in [FEATURE_MATRIX.md](FEATURE_MATRIX.md), and the next steps are in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Audit and decisions

- [x] Inspected repository: only `REQ.md` existed; no prior application or repository instructions.
- [x] Recorded architecture and checked official framework APIs.
- [x] Initialized private pnpm/Turborepo and uv workspaces with lockfiles.
- [x] Consolidated the first domain implementation into `packages/core` rather than empty packages.
- [x] Added migrations, Docker development infrastructure, generated OpenAPI types, and CI checks.

## First slice

- [x] Real Playwright Chromium, discovered form fields and HTML constraints.
- [x] Seeded Faker datasets: positive, missing required input, invalid email, minimum-length boundary.
- [x] Conditional LangGraph discover/select/execute/verify loop.
- [x] Structured Gemini adapter with no production mock fallback.
- [x] Deterministic local-origin and input-authorization policies.
- [x] Shared tool/runtime/model/token budgets; repeated/unknown dataset rejection.
- [x] Fresh-context independent replay, screenshots, typed findings.
- [x] Literal-template regression generation, tested against broken and corrected control fixtures.
- [x] Authenticated API, SQLAlchemy persistence, Celery atomic claim, SSE cursor replay.
- [x] PostgreSQL graph-checkpoint integration, verified by pausing and resuming live runs.
- [x] Project-scoped vector retrieval with Qdrant and local FastEmbed embeddings; Markdown knowledge is optional planner context.
- [x] Read-only run mode can discover a page without Gemini or form submissions.
- [x] Authenticated API can store project-host-only Playwright state encrypted at rest and inject it into fresh worker contexts by opaque reference.
- [x] Bounded same-origin link discovery with page-local form targeting and a configurable `max_pages` budget.
- [x] Stale form handling re-observes and remaps unique matching forms; side-effecting submissions are never retried automatically.
- [x] Semantic field mappings with confidence, consistent password/date values, password confirmation mismatch scenarios, numeric/date/length boundaries, and safe bounded upload fixtures.
- [x] Adaptive boundary datasets from field-attributed runtime validation messages; planner priorities include objective/focus relevance and prior scenario results.
- [x] Structured acceptance/rejection/inconclusive evidence and bounded run coverage metrics.
- [x] Authenticated run subresources for forms, datasets, scenarios, findings, and coverage, plus dependency readiness checks.
- [x] Bounded browser console, failed-request, and same-origin HTTP error evidence with sensitive-value redaction; no request bodies or headers are collected.
- [x] Run UI, timeline, datasets, findings, reports and evidence download. First built with Next.js, since replaced.
- [x] Real Next.js demo and measured **fixture-provider** evaluation.
- [x] Tests, lint checks, type checks, production builds and UI smoke execution for the first milestone.
- [x] Real Gemini planning demonstration, see [EVALUATION.md](EVALUATION.md).
- [x] Live PostgreSQL, Redis, Celery, Qdrant and checkpointer verification in Docker.
- [ ] Verify frontend receives a live model-driven worker execution, end to end.

## Backend extension

- [x] Exploration of tabs, menus, dialogs, disclosures, pop-up tabs and multi-step forms, with an application map.
- [x] Accessibility (axe-core), responsive, link, control and runtime audits with independent verification.
- [x] State and action fingerprints, no-progress detection, failure classes and browser relaunch.
- [x] Finding states, severity review, and regressions compiled from typed steps and executed once.
- [x] Users with project ownership, operator-only approvals, active-run limits and an audit log.
- [x] Browser pinned to the target address; tested application on an internal network.
- [x] Artifact retention, redacted JSON logs, and a metrics endpoint.
- [x] Same-origin iframes, custom dropdowns, and multi-step forms that create their steps on demand.
- [x] Saved-login runs, checked against a fixture site.
- [x] Expiring and replaceable user tokens, request limits, and deletion of projects and knowledge sources.
- [x] Two workers processing one queue.
- [x] Live checks of pause, resume, cancel, worker loss, sessions storage, retrieval and retention. See [EVALUATION.md](EVALUATION.md).

## Dashboard

- [x] TanStack Start dashboard and landing page in place of the Next.js dashboard. See [FRONTEND.md](FRONTEND.md).
- [x] Live run map, page screenshots, findings with evidence, severity review, test data, activity and report.
- [x] Projects, documents, saved logins, people, approvals, audit log and setup status.
- [x] Encrypted sign-in cookie, same-origin API proxy and content security policy.
- [x] Any site can be tested, through a proxy that protects private addresses; invalid certificates are reported.
- [x] A run that uses Gemini, started and watched from the dashboard.
- [x] Live browser on the run page, and signing in there before a run. Checked on local sites, and on 2026-12-17 a person signed in to a real application this way.
- [x] Full website test: every kind of page, controls, fields outside forms, and forms with or without a `<form>` element, with a visible pointer. Checked on a local site with planted defects, not yet on a large application.

## Next milestones, in order

1. Measure AI runs on several unfamiliar applications: decision validity, cost, coverage and false positives.
2. Update the Python tests that describe earlier behavior, add coverage for the extension, and run the suite.
3. Close the blocking items in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

The entire REQ.md is **not marked complete**. No public deployment was performed. Production readiness: **not ready**.
