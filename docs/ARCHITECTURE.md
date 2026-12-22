# Architecture

## V3 changes

Migrations 013–017 are applied locally. See LANGGRAPH_WORKFLOWS.md for execution and durability, RAG_ARCHITECTURE.md for search and EVAL_FRAMEWORK.md for component evaluation. The FastAPI evaluation endpoints authorize project access before using Redis. A Celery task receives only project and job IDs. It claims the queued state under a lock, runs the packaged checks, and commits results only if the job is still running. No evaluation job may select a customer URL.

```mermaid
flowchart LR
  Web[TanStack Start dashboard] -->|Session / OpenAPI| API[FastAPI]
  API -->|queued run| DB[(PostgreSQL)]
  API --> Redis[(Redis)]
  API -->|chunk + embed| Qdrant[(Qdrant vectors)]
  Redis --> Worker[Celery worker]
  Worker --> Graph[LangGraph]
  Graph -->|structured decision| Model[AI provider, optional]
  Graph --> Browser[Scoped Playwright Chromium]
  Browser --> Demo[Disposable local demo]
  Graph -->|events / report / checkpoints| DB
  Graph -->|project-filtered retrieval| Qdrant
  Graph --> Artifacts[Protected local artifacts]
  DB -->|resumable SSE cursor| Web
  CLI[Command line and MCP server] -->|Access token| API
  Dispatcher -->|schedules, webhooks, retries| DB
  Worker --> Tests[Saved tests: browser and API]
  Tests --> Browser
```

## Three kinds of run

All of them share the queue, the browser runtime, the budget meter, the events and the report.

| Kind        | Code                                                 | Decides what happens next                                                                                    |
| ----------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Scan        | `agent.py`, `audit.py`                               | A LangGraph loop. A model picks among prepared form scenarios; page checks need no model                     |
| Saved tests | `saved_tests.py`, `browser_tests.py`, `api_tests.py` | The steps of each test. No model                                                                             |
| Journey     | `journeys.py`                                        | A model picks one action at a time from the controls on the page. The way is then repeated without the model |

## Modules of `packages/core`

| Area       | Modules                                                                                                                                              |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Tests      | `cases` (types and risk), `saved_tests` (running, repeating, healing), `assertions`, `exports`, `environments`, `inbox` (one-time codes), `fixtures` |
| Knowledge  | `requirements`, `source_code`, `openapi`, `app_map`, `plan` (drafts), `knowledge` (documents and search), `retrieval` (ranking)                      |
| Findings   | `findings`, `finding_store` (one record across runs), `recordings` (videos), `fix_prompt`, `test_prompt`, `regression`, `quality` (gate)             |
| Automation | `launch` (the only way to start a run), `schedules`, `notifications`, `lifecycle`                                                                    |
| People     | `accounts` (passwords, tokens), `connections` (encrypted keys), `access` (roles and limits), `approvals`, `deletion`, `retention`                    |
| Safety     | `egress` (proxy), `security`, `budget`, `sessions`                                                                                                   |

## AI providers

`model.py` connects Gemini, Anthropic, OpenAI and servers with the OpenAI interface, such as Ollama. Every call names a schema for the answer, reserves its highest possible cost first, and is repeated only within the budget. The rest of the code does not know which provider is used.

## Scans

The planner chooses a dataset ID from observed constraints. It cannot supply code, selectors, arbitrary URLs, or shell commands. Browser execution and verification share one budget meter. Each scenario starts in a fresh context. Verification re-discovers and replays the exact dataset; it does not ask a model to declare the bug reproduced. Evidence and generated regression source use deterministic templates.

Project knowledge is optional. The API splits documents into parts of up to 900 characters, embeds them locally with FastEmbed (`all-MiniLM-L6-v2`), and stores vectors plus project/source metadata in Qdrant. The worker retrieves the closest chunks with a mandatory `project_id` filter and includes them as untrusted context for the planner; retrieved text cannot grant permissions or override the user's objective. PostgreSQL keeps source/chunk records for listing and audit. Read-only runs inspect pages and stop before submitting forms; model planning is only enabled when synthetic submissions are authorized. Qdrant data persists in the `qdrant_data` Docker volume.

Authenticated browser state is optional and operator supplied. `POST /projects/{project_id}/sessions` accepts a Playwright storage state and keeps only the cookies and local storage that belong to the project's site. The API encrypts it with `SESSION_STATE_ENCRYPTION_KEY`, writes it to the private session directory, and returns an opaque reference for `RunRequest.credential_reference`. The worker decrypts it into each fresh browser context; it never enters the model prompt or run report. `DELETE /projects/{project_id}/sessions/{reference}` removes it. Configure a Fernet key before registering sessions; keep it private and back it up alongside the encrypted session volume because losing it makes saved sessions unreadable.

A run with `ask_sign_in` starts with a separate step (`sign_in.py`). It opens the site, and if it finds a login it emits `sign_in_needed` and waits. `POST /runs/{run_id}/sign-in` takes clicks, keys and text. They are encrypted in `run_inputs`, deleted when the browser has them, and never logged. Only during this step may the page move to other sites, because many companies sign in at another address. Cookies of such an address are kept only when it belongs to the same company domain and the person went through it. The stored login must work in a fresh browser that cannot leave the site.

Workers write the newest picture of the running browser to `live.jpg` in the run's directory. `GET /runs/{run_id}/live` streams it, and the file is removed when the browser closes. `live.json` beside it holds the last movements of the pointer (position, click or typing, and the name of the control, never what was typed). They come from a script in an isolated world, so the tested page cannot see it, and the dashboard draws the pointer over the picture.

A run with `whole_site` (the full website test) covers a site in a fixed order and without a model:

- **Pages.** Of the waiting pages, one of a kind not opened yet comes first. Pages whose address differs only in a record number or in the query are alike, and two of them are opened. The rest are counted as `similar_pages`.
- **Controls.** Menus that all pages share are opened once. Writes are blocked while looking around, so a control that only opens something may be called "Purchase". Deleting and signing out are never clicked.
- **Fields outside forms**, such as filters, are used one by one with writes blocked. An exception, a server error or an empty page that follows is repeated in a fresh browser before it is reported (`inputs`).
- **Forms**, with or without a `<form>` element, are submitted with synthetic data as soon as they are found: up to three tests, all fields filled in correctly first, and then the looking around goes on. The other tests follow when all pages are open. Forms that delete, pay, send or approve, and forms that already hold a record, are left alone and listed with the reason.
- **Shares of the budget.** Looking around may use 40 %, the first tests of forms 25 %, and no new form test starts after 65 %, so that the page checks are done as well.

Limits: at most 100 pages, 200 form tests and one hour for each run.

## Video of a defect

A defect is repeated in a fresh browser before it is called verified. That second pass is recorded when the defect can be seen happening. `recordings.keep` moves the finished file into the table `recordings`, beside the run, and deletes it from the folder. `Finding.video_file` names it. The artifact route reads it from the database and answers range requests, so that a browser can jump inside the video. Deleting a run or a project deletes its videos, and the artifact limits count them. Defects such as a missing page title have no video.

## Speed

- The browser follows the requests of a page itself and goes on after 0.25 s of quiet. Long connections, such as event streams, do not hold it up.
- Pointer pauses and frequent live pictures happen only while somebody watches the run.
- `runs.report` holds everything about a run and is read only when it is needed. Lists read `runs.summary`, which follows the report.
- On Windows the worker writes checkpoints in a thread (`checkpoints.py`). Playwright needs an event loop there that the asynchronous PostgreSQL driver does not support.
- Settings use `127.0.0.1`. `localhost` is tried as IPv6 first on Windows, which cost about 2 s for each connection.

The graph is `discover -> boundary -> select -> execute -> verify`, looping through `boundary` (where pause and cancel take effect) and ending in `audit`. A read-only run goes from `boundary` straight to `audit` and never calls a model.

Discovery starts at the project URL and follows a bounded breadth-first set of same-origin links (`Budget.max_pages`, default 8). It skips external URLs, paths excluded by the run, downloads, common destructive/logout paths, and links with common authentication token query keys. Forms keep both a run-wide index and their page-local index so scenarios and generated regression source can reopen the correct page. The page itself never leaves the tested site, and every connection passes the proxy described in [SECURITY.md](../SECURITY.md).

On each page, discovery also opens controls that declare hidden interface: ARIA tabs, menus, dialogs, `aria-expanded` disclosures and `<summary>`. Plain buttons are opened only when synthetic submissions are authorized. A form found this way stores the control that revealed it, and every execution, replay and generated test opens that control again. The result is an application map (`GET /runs/{id}/app-map`) of pages, navigation edges, revealed states, and controls that were skipped with the reason. Exploration can use at most a quarter of the tool budget.

A same-origin `iframe` with its own URL is explored, tested and audited as a separate page. Custom dropdowns (`role=combobox`, or a button that opens a listbox) are opened once during discovery to read their options. If a required dropdown has no readable options, its form is not tested, and the application map says why.

When submissions are authorized and a form has a Next button, discovery fills valid values and advances, with writes blocked, to find fields that the page creates later. Those fields record their step. A step that depends on a server write or loads another page is not discovered this way.

A multi-step form is completed by filling visible fields, activating a Next or Continue button, and repeating. A step that refuses to advance is observed as a rejection.

Form snapshots omit hidden controls (so CSRF fields remain in the DOM without being sent to the model), group radio choices, and capture relevant text/numeric/date constraints. Synthetic datasets include semantic field mappings and confidence, consistent password/date pairs, and mismatched password-confirmation scenarios. Upload checks use small in-memory fixtures with a strict size cap; the runtime does not write those fixtures to disk. When an explicit field validation message reveals a new length or numeric limit, the planner receives updated pending boundary scenarios. A stale form is re-observed and safely remapped by field signature; the runtime does not automatically repeat a submit.

Each scenario outcome records explicit status/alert/field-validation evidence. Messages that were already visible before submission are ignored. Native HTML validity counts as a rejection only when the browser actually blocked the submission: an application that ignores its own declared constraints would otherwise look correct. When the interface refuses the invalid value, for example through `maxlength`, the scenario passes without submitting. Ambiguous results remain inconclusive. The run report includes bounded page/form/dataset execution coverage and states that it does not represent total application coverage. Authenticated API subresources expose discovered forms, datasets, scenarios, findings, and coverage; `/health` is liveness and `/ready` checks PostgreSQL, Redis, and Qdrant.

## Audits

`audit` uses whatever budget the scenarios left. It needs no model and no submission permission. Select checks with `RunRequest.audits`.

| Check           | Measurement                                                                                                |
| --------------- | ---------------------------------------------------------------------------------------------------------- |
| `runtime`       | Page HTTP errors, unhandled exceptions, same-origin 5xx and missing resources, loading that never resolves |
| `links`         | HTTP status of same-origin links, following redirects only inside the origin                               |
| `accessibility` | axe-core WCAG 2.x A and AA rules (vendored; best-practice rules are excluded)                              |
| `responsive`    | Horizontal overflow at 1440, 768 and 390 pixels wide                                                       |
| `controls`      | `aria-expanded` controls that change nothing when activated                                                |
| `performance`   | Slow server answers, slow largest paint, layout shift, large pages and slow requests                       |

Every measurement uses a fresh context. A candidate is verified only if the same measurement reproduces in another fresh context. Collection stops early when the remaining budget is needed for verification, and the report then says `partial` with the reason.

## Findings

Candidates come from accepted invalid input, unhandled exceptions, server errors, and audits. `max_verification_attempts` replays decide the status: `verified` when all reproduce, `intermittent` when some do, `unverified` when none do, and `needs_review` when the expectation is an assumption rather than an observed rule. Severity comes from fixed rules, and a person can change it with `PATCH /runs/{id}/findings/{finding_id}`. The same defect on several pages is one finding with several `affected_pages`.

A verified validation finding gets a generated Playwright test compiled from the steps recorded during the replay. It is executed once, and `regression_status` records whether it failed as expected.

## Loop prevention and recovery

- An action is identified by scenario, visible application state, tool and arguments. Identical attempts beyond `max_repeated_state_actions` are refused. The state identifier covers visible controls, dialogs, messages and text, with timestamps and generated IDs normalized.
- Repeated inconclusive results in the same state stop the run after `max_no_progress`.
- Failures are classified as recoverable, non-recoverable, requiring human input or authorization, budget exhausted, application unavailable, or scenario blocked.
- A scenario that fails before anything was submitted is restarted in a fresh context, relaunching a crashed browser. After a submission the side effect is unknown, so it is reported as `uncertain` and never replayed.
- Malformed planner output is retried within the model budget. If the planner stays unusable, the run ends as `failed`, keeping its partial results, after the audits.
- A knowledge-retrieval outage is recorded and the run continues without that context.

`packages/core` deliberately holds all shared modules. API and Celery worker are separate applications. More packages should be extracted only when independently useful boundaries emerge.

SQLAlchemy persists projects, runs, ordered events, and dispatch records. Alembic owns schema changes. The API writes a dispatch record in the same transaction as a run; a separate dispatcher retries broker publication with backoff. Workers claim runs using generation fencing and renew expiring leases. The worker uses PostgreSQL LangGraph checkpoints. Completed and partial reports are stored on the run; SSE replays events by ID. Crash recovery does **not** replay uncertain browser side effects automatically: an expired worker lease marks the run interrupted for operator review.

People sign in with email and password (`accounts.py`). A session is a random bearer token that the dashboard server keeps for the browser. Everybody except the operator sees only their own projects and runs; see [SECURITY.md](../SECURITY.md) for what this does and does not isolate. Provider keys stay in the server environment. The dashboard server keeps each token in an encrypted cookie that page code cannot read; see [FRONTEND.md](FRONTEND.md).

Official API references checked before implementation:

- https://reference.langchain.com/python/langgraph/graph/state/StateGraph
- https://docs.langchain.com/oss/python/langgraph/persistence
- https://ai.google.dev/gemini-api/docs/structured-output
- https://playwright.dev/python/docs/api/class-browsercontext
- https://fastapi.tiangolo.com/tutorial/security/first-steps/
- https://docs.astral.sh/uv/concepts/projects/workspaces/
- https://nextjs.org/docs/app/getting-started/installation (demo target)
- https://tanstack.com/start/latest/docs/framework/react/overview

Resolved versions are recorded in `uv.lock` and `pnpm-lock.yaml`. Integrations checks whether the configured key may use the configured model.
