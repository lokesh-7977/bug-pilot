# BugPilot AI

BugPilot tests web applications in a real browser and over their API, repeats every problem it finds, and turns confirmed problems into tests. **It runs locally in Docker for people who trust each other. It is not a production release.**

- **Without AI:** scan a site from its address, save and run browser and API tests, compare API versions, run on a schedule and in CI.
- **With an AI model (optional):** test forms, try user journeys and draft tests. No provider has been used successfully yet, so this part is **not verified live**.

| Read                                                                                     | For                                        |
| ---------------------------------------------------------------------------------------- | ------------------------------------------ |
| [Product](docs/PRODUCT.md), [user flows](docs/USER_FLOWS.md)                             | What it does and how to use it             |
| [Feature matrix](docs/FEATURE_MATRIX.md), [plan](docs/IMPLEMENTATION_PLAN.md)            | What works, what does not, what comes next |
| [Architecture](docs/ARCHITECTURE.md), [dashboard](docs/FRONTEND.md), [API](docs/API.md)  | How it is built                            |
| [Deployment](docs/DEPLOYMENT.md), [testing](docs/TESTING.md)                             | Running and checking it                    |
| [Security model](docs/SECURITY.md), [production readiness](docs/PRODUCTION_READINESS.md) | Limits you should know                     |

## Start locally

Prerequisites: Node 24, pnpm 11.2.2, Python 3.12+, uv, Docker Desktop (or local PostgreSQL and Redis).

```powershell
pnpm install
uv sync --all-packages
uv run python infrastructure/scripts/configure_local.py   # creates .env only if it is missing
```

No API key belongs in `.env`. Keys for an AI model, GitHub and Qdrant are entered in the dashboard under Integrations and stored encrypted in the database. An AI model is optional, and nothing is spent before you save a key and allow paid requests there.

For the local services route:

```powershell
docker compose up -d postgres redis
uv run python infrastructure/scripts/migrate.py
$env:PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/browsers"
uv run playwright install chromium
pnpm dev
```

Open http://localhost:3000. The first visit asks for the name, email address and password of the operator. Then create a run targeting `http://localhost:3001`. `pnpm dev` starts the frontend, demo, API, and Celery worker. Windows development uses Celery's solo pool; use Linux workers for deployment. The migration initializes application tables and LangGraph checkpoint tables. A browser-directory environment variable must also be available to the worker; `.env.example` includes the workspace-relative path.

Alternatively, run the whole backend in Docker:

```powershell
uv run python infrastructure/scripts/configure_local.py   # creates .env only if it is missing
docker compose up -d --build
pnpm --filter @bugpilot/web build
pnpm --filter @bugpilot/web start
```

The demo is `http://demo:3001`. Any other site can be added as a project too: a public address, or an app on this computer such as `http://localhost:5173`. A local app has to listen on `127.0.0.1` (Vite: `--host 127.0.0.1`). See [the deployment guide](docs/DEPLOYMENT.md).

If the sandbox restricts global caches or the OS temporary directory:

```powershell
New-Item -ItemType Directory -Force .cache/tmp | Out-Null
$env:UV_CACHE_DIR="$PWD/.cache/uv-clean"
$env:TEMP="$PWD/.cache/tmp"
$env:TMP=$env:TEMP
pnpm install --store-dir .cache/pnpm
uv sync --all-packages --link-mode copy
```

## Checks and repeatable evaluation

```powershell
pnpm contracts
pnpm lint
pnpm typecheck
pnpm build
$env:PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/browsers"
uv run pytest -q --basetemp=artifacts/pytest -p no:cacheprovider --junitxml=artifacts/test-results.xml
```

With the built demo running (`pnpm --filter @bugpilot/demo start`), run:

```powershell
uv run python infrastructure/scripts/evaluate_local.py
```

This explicitly uses a **test fixture planner**, makes zero model calls, and writes measured results to `artifacts/local-fixture-evaluation/`. It runs generated regressions and confirms their expected assertion failure against the intentionally broken demo. Automated integration tests also verify these regressions pass on the corrected control fixture.

In the Docker stack, the real demo run reproduced both planted validation defects and one genuine accessibility defect, with **78 browser tool calls**, **0 model calls** and **0 provider cost**. These are execution-mechanics results, not autonomous-model benchmarks. See [the evaluation record](docs/EVALUATION.md).

## Repository map

| Path             | Responsibility                                                                                 |
| ---------------- | ---------------------------------------------------------------------------------------------- |
| `apps/web`       | Landing page and dashboard. See [docs/FRONTEND.md](docs/FRONTEND.md)                           |
| `apps/api`       | Authenticated HTTP API and job dispatch                                                        |
| `apps/worker`    | Celery execution and PostgreSQL graph checkpoints                                              |
| `apps/demo`      | Synthetic registration application with intentional defects                                    |
| `packages/core`  | Typed contracts, browser runtime, agent, data generation, policies, storage, regression output |
| `infrastructure` | Dockerfiles, migrations, API generation, evaluation scripts                                    |
| `tests`          | Real-browser integration, API, safety, budget, and property-based tests                        |
| `docs`           | Architecture, milestone progress, measured results                                             |

## Boundaries and next work

Test only sites you own or have permission to test. Form testing submits real data. Validation findings cover observed `required`, email, numeric, date, length and confirmation constraints, and they describe what the interface shows, not what a backend stored. This is not general business-rule inference.

Not supported: cross-origin iframes, multi-select dropdowns in AI form scans, multi-step forms whose next step needs a server write, and browsers other than Chromium.

See [known limitations and readiness](docs/PRODUCTION_READINESS.md), the [feature matrix](docs/FEATURE_MATRIX.md) and [security](SECURITY.md). Do not publicly deploy this preview.
