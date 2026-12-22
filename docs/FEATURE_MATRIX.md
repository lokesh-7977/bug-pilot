# Feature matrix

## V3 acceptance audit, 17 December 2026

The table records evidence for each capability. Test references identify related coverage. A partial demonstration stays in progress. The older module inventory below is historical.

| ID  | Capability                     | Status                 | Evidence and limits                                                                                                       |
| --- | ------------------------------ | ---------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| F01 | Autonomous website exploration | in progress            | test_whole_site.py. Demo recorded workflows and values. Complex frames still need coverage                                |
| F02 | Public websites                | in progress            | test_security.py. Explicit scopes enforced. No external site tested here                                                  |
| F03 | Localhost applications         | live verified          | test_api.py. Demo via localhost:3001 completed                                                                            |
| F04 | Fully local execution          | in progress            | test_understanding.py. Local provider configuration exists. Offline model trial pending                                   |
| F05 | Testing without AI             | live verified          | test_whole_site.py. Demo completed without a model planner                                                                |
| F06 | AI-driven exploration          | in progress            | test_browser_agent.py. Goal-directed model exploration still needs live release evidence                                  |
| F07 | Source code analysis           | in progress            | test_understanding.py. Local source indexing exists. GitHub and business logic extraction need verification               |
| F08 | PRD understanding              | automated tests passed | test_understanding.py. Requirements carry versions and sources                                                            |
| F09 | Automatic test planning        | in progress            | test_understanding.py. Structured proposals require review. Live planning remains open                                    |
| F10 | Feature coverage map           | in progress            | test_understanding.py. Map exists. End-to-end trace completeness unmeasured                                               |
| F11 | Form validation                | automated tests passed | test_staff_app.py. Clean and planted Staff builds exercised                                                               |
| F12 | Multi-step journeys            | in progress            | test_browser_agent.py. Journey coverage and cleanup need broader verification                                             |
| F13 | Backend API testing            | in progress            | test_saved_tests.py. REST supported. GraphQL-specific checks outstanding                                                  |
| F14 | API contract testing           | in progress            | test_contracts.py. OpenAPI checks exist. GraphQL compatibility outstanding                                                |
| F15 | Accessibility                  | automated tests passed | test_whole_site.py. axe checks in audit.py                                                                                |
| F16 | Mobile layout                  | in progress            | test_whole_site.py. Viewport checks exist. Clipped controls need coverage                                                 |
| F17 | SSL certificates               | in progress            | test_security.py. Certificate checks need an independent expiry demonstration                                             |
| F18 | Broken links                   | in progress            | test_whole_site.py. Scoped links plus optional external HEAD. External paths unverified                                   |
| F19 | Independent bug reproduction   | automated tests passed | test_browser_agent.py. Independent reproduction in fresh contexts                                                         |
| F20 | Regression generation          | automated tests passed | test_browser_agent.py. Python regression generation and execution                                                         |
| F21 | Reusable regression suites     | in progress            | test_saved_tests.py. Suite history exists. Import currently accepts CaseInput JSON                                        |
| F22 | Self-healing                   | in progress            | test_saved_tests.py. Locator repair recorded. Verify on more layout changes                                               |
| F23 | Screenshots and evidence       | automated tests passed | test_evidence.py. Screenshots and evidence access checks                                                                  |
| F24 | Video recordings               | live verified          | test_evidence.py, test_recordings.py. Each visible defect has a video, stored in the database and played in Chromium      |
| F25 | Authentication testing         | in progress            | test_evidence.py. Sessions and manual login. OAuth coverage incomplete                                                    |
| F26 | Email/SMS OTP                  | in progress            | test_evidence.py. Inbox and manual codes. SMS provider outstanding                                                        |
| F27 | Custom fixtures                | automated tests passed | test_evidence.py. Fixture hooks and teardown tests                                                                        |
| F28 | Parallel agents                | in progress            | test_saved_tests.py. Saved test and audit concurrency. Independent graph isolation needs proof                            |
| F29 | Pause/resume                   | in progress            | test_pause_resume.py and integration/test_recovery.py. Whole-site recovery passed. Other execution types stop for review. |
| F30 | AI spending limits             | in progress            | test_understanding.py. Per-run metering. Cross-worker spending reconciliation needs proof                                 |
| F31 | MCP server                     | automated tests passed | test_automation.py. MCP agent integration exercised                                                                       |
| F32 | IDE integration                | in progress            | test_automation.py. Client setup documented. External IDE unverified                                                      |
| F33 | Coding agent feedback          | live verified          | test_fixing.py and check_demo_dashboard.py. Chromium copied the displayed Demo prompt.                                    |
| F34 | GitHub                         | blocked                | test_automation.py. Real GitHub integration pending credentials                                                           |
| F35 | CI/CD                          | in progress            | test_automation.py. CI reports and change selection. Remote pipeline not run                                              |
| F36 | Scheduled testing              | automated tests passed | test_automation.py. Schedules and overlap tests                                                                           |
| F37 | Team workspaces                | automated tests passed | test_workspaces.py. Workspace access and invitation tests                                                                 |
| F38 | Audit logs                     | in progress            | test_workspaces.py. Audit and authorization tests. Search coverage needs verification                                     |
| F39 | Production deployment          | blocked                | test_lifecycle.py. Local upgrade verified. Hosted deployment outside authorized scope                                     |

## Historical inventory

State on 2026-12-17. Modules are those of the platform specification.

| Status      | Meaning                                                                       |
| ----------- | ----------------------------------------------------------------------------- |
| Tested      | Implemented, and automated tests pass                                         |
| Live        | Also seen working in the running Docker stack against a local site            |
| Partial     | Part of the module works. The last column says what does not                  |
| Pending     | Works against a stand-in. The real service has never been called successfully |
| Not started | No code                                                                       |

"Live" never means that an outside service was used. Rows that depend on one say "Pending".

| Module                 | Status          | Works                                                                                                                                                                                  | Missing or limited                                                                                                                                         |
| ---------------------- | --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. Exploration         | Live, partial   | Public and local sites, pages, menus, tabs, dialogs, same-origin frames, multi-step forms, app map, skipped paths, page and step limits, loop prevention                               | Cross-origin frames; canvas; drag and drop; steps that need a server write to appear                                                                       |
| B. Source code         | Live, partial   | ZIP upload, folder through the command line, pages and endpoints of common Python, JavaScript and TypeScript frameworks, existing tests, incremental comparison                        | Components, database schemas, validation rules and dependencies between modules are not extracted; code is not indexed for search. GitHub reading: pending |
| C. Requirements        | Live, partial   | PDF, Word, Markdown, text, JSON; rules word for word, review, versions, links to tests                                                                                                 | User stories and roles are not separated; scanned PDFs are not read                                                                                        |
| D. Test planning       | Live, partial   | Drafts from pages, forms, endpoints and requirements without AI; priority, risk, requirement links, approval                                                                           | Drafts written by AI: pending. No estimate of the cost of a test                                                                                           |
| E. Coverage            | Live            | Pages, endpoints and requirements with real totals, untested items, results                                                                                                            | Executed source code is not measured                                                                                                                       |
| F. Forms               | Live, partial   | Text, number, date, choice, file, custom lists, conditional and multi-step fields; valid, invalid and boundary data. Saved tests also support multi-select, rich text and autocomplete | AI form scans do not fill multi-select, rich text and autocomplete fields                                                                                  |
| G. User journeys       | Pending         | Goal, steps, proof, replay in a fresh browser, draft test; step, time and cost limits                                                                                                  | Only run with a scripted model so far                                                                                                                      |
| H. API tests           | Live, partial   | REST, chained values, checks on status, headers, JSON, schema and time; logins; variables                                                                                              | GraphQL has no support of its own; endpoints are not learned from browser traffic; no rate-limit tests                                                     |
| I. API contracts       | Live, partial   | OpenAPI import, generated tests, schema checks, versions, breaking changes                                                                                                             | GraphQL schemas; consumer contracts                                                                                                                        |
| J. Page checks         | Live, partial   | Errors, links, accessibility, small screens, dead controls, certificates, speed, layout shift, picture comparison                                                                      | Links to other sites are not checked                                                                                                                       |
| K. Verification        | Live            | Repeat in a fresh browser, ten statuses, deduplication, reopening, reasons                                                                                                             |                                                                                                                                                            |
| L. Regression tests    | Live            | Generated, run once, linked to the finding, exported as pytest                                                                                                                         | Python only                                                                                                                                                |
| M. Test management     | Live, partial   | Write, edit, versions, tags, suites, environments, history, unstable tests, disable with reason                                                                                        | Tests written elsewhere cannot be imported; two runs cannot be compared side by side                                                                       |
| N. Healing             | Tested          | Moved or renamed elements, shown before and after, approval; checks are never changed                                                                                                  | No visual matching                                                                                                                                         |
| O. Evidence            | Live            | Pictures, marked pictures, video, trace, console, requests without secrets, steps, retention, space limit                                                                              |                                                                                                                                                            |
| P. Login tests         | Tested, partial | Tokens, keys, user name and password, saved sessions, login tests, several users, expired session                                                                                      | OAuth only through a login test or a saved session; nobody can take over the browser by hand                                                               |
| Q. One-time codes      | Tested, partial | Authenticator codes, codes typed by a person (live), Mailpit                                                                                                                           | Real Mailpit: pending. No text message provider                                                                                                            |
| R. Fixtures            | Tested          | Setup and cleanup tests for a run and for a test, made-up files, simulated answers                                                                                                     | Databases cannot be filled directly; no custom code                                                                                                        |
| S. Parallel work       | Tested          | Up to four browsers in a run; tests that change data take turns; shared budget                                                                                                         | Page checks and saved tests only; AI scans act one after another                                                                                           |
| T. Runs and budgets    | Live            | Start, pause, resume, stop, run again, live progress, worker loss, limits on time, pages, steps, tokens and cost                                                                       | An interrupted run is not continued                                                                                                                        |
| U. MCP server          | Tested          | 14 tools to read, propose, run and verify                                                                                                                                              | Importing documents and approving tests are left to people                                                                                                 |
| V. Feedback for agents | Tested, partial | Expected, actual, steps, evidence, requirements, test code, confidence                                                                                                                 | The likely cause in the source code and a suggested fix are not given                                                                                      |
| W. GitHub              | Pending         | Issues after approval, duplicate check, check on a commit, comment on a pull request, commit and branch on a run                                                                       | Never used with a real token. No GitHub App, no incoming webhooks; closing a finding does not update its issue                                             |
| X. CI                  | Tested, partial | Command line, exit codes, JUnit, JSON, Markdown, quality gate, examples for GitHub and GitLab                                                                                          | Examples never ran on those services. Tests are not chosen by changed files; coverage cannot block a release                                               |
| Y. Schedules           | Live            | Daily, weekly, cron, time zones, no overlap, history, run now                                                                                                                          | A failed start is not repeated before the next time                                                                                                        |
| Z. Workspaces          | Tested          | Five roles enforced by the API, invitations, restricted environments, monthly AI and run limits                                                                                        | Invitations are links; no email is sent                                                                                                                    |
| AA. Audit and notices  | Live, partial   | Searchable log, signed webhooks with retries, message in the dashboard when a run ends                                                                                                 | Slack: pending. No email of its own                                                                                                                        |
| AB. Production         | Partial         | Compose, migrations, health and readiness, JSON logs, metrics, resource limits, graceful stop                                                                                          | See [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md). Not ready for hosting                                                                              |

## Product experience

| Part                                                                    | Status |
| ----------------------------------------------------------------------- | ------ |
| Scan with nothing but an address                                        | Live   |
| Six kinds of run, with an alternative when something is missing         | Live   |
| Overview, Projects, Runs, Findings, Test suites, Integrations, Settings | Live   |
| State of database, queue, workers and browser                           | Live   |
| Light and dark theme, phone width                                       | Live   |

## Waiting for outside access

| What                                          | Needed                                                |
| --------------------------------------------- | ----------------------------------------------------- |
| Anthropic, OpenAI and Ollama                  | A key or a server. Only Gemini has been used for real |
| GitHub issues, checks, comments, private code | A token and a list of repositories                    |
| Slack, Mailpit                                | A webhook address; a Mailpit server                   |
