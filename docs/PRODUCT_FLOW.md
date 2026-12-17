# BugPilot — Product & User Flow

## 1. Product overview

**BugPilot is a local-first autonomous AI QA engineer that understands applications, discovers bugs, generates tests, verifies failures and prevents regressions.**

A developer connects a website, running application or source repository. BugPilot explores the application, learns its requirements, builds a test plan, executes real browser and API tests, independently verifies suspected bugs and generates reusable regression tests.

The product has three interfaces sharing one testing engine: web dashboard, CLI and MCP for AI coding agents.

### Product principles

- URL-first: start a basic scan with only a URL.
- AI is optional for deterministic testing.
- Advanced configuration is progressively disclosed.
- Evidence matters more than AI guesses.
- Tests are reusable, versioned and independently verifiable.
- Local execution and privacy are defaults; hosted execution is optional.
- State-changing tests require appropriate authorization and safe environments.

## 2. End-to-end product flow

```mermaid
flowchart TD
    A[Connect application] --> B[Choose testing mode]
    B --> C{Existing test suite?}
    C -->|Regression mode| I[Execute tests]
    C -->|New exploration| D[Discover application]
    D --> E[Build feature map]
    E --> F[Generate test plan]
    F --> G[Review scope and risk]
    G --> H[Approve when required]
    H --> I
    I --> J[Evaluate assertions and collect evidence]
    J --> K{Suspected bugs?}
    K -->|Yes| L[Independent verification]
    L --> M[Generate and validate regression tests]
    M --> N[Results and coverage report]
    K -->|No| N
    N --> O[Developer reviews and fixes bugs]
    O --> P[Run regression tests]
    P --> Q{Fix verified?}
    Q -->|No| O
    Q -->|Yes| R[Resolve finding]
    R --> S[Continuous testing via CI or schedules]
    S --> I
```

Quick scans bypass AI planning and use deterministic checks. Existing suites bypass discovery unless explicitly refreshed. A clean run may proceed directly to continuous testing without a fix workflow.

## 3. First-time user journey

| Step              | User action                                                | BugPilot behavior                                            |
| ----------------- | ---------------------------------------------------------- | ------------------------------------------------------------ |
| 1. Welcome        | Open BugPilot                                              | Check service and browser readiness; offer optional AI setup |
| 2. Create project | Enter name and URL                                         | Validate target and create project                           |
| 3. Add context    | Optionally connect code, PRD, API specs or credentials     | Index approved context and configure environment             |
| 4. Choose mode    | Select Quick Scan, Full AI, E2E, API, Regression or Custom | Show relevant options only                                   |
| 5. Review         | Confirm target, permissions and budgets                    | Validate prerequisites and safe execution scope              |
| 6. Start          | Launch run                                                 | Show live execution and findings                             |
| 7. Review results | Inspect failures and coverage                              | Provide verified evidence and reusable tests                 |
| 8. Continue       | Fix, retest or schedule                                    | Maintain historical results and regression suites            |

The minimum happy path is **enter URL → choose Quick Scan → start → view findings**. Do not require repository access, PRDs, credentials or an AI key for this path.

## 4. Testing modes

| Mode                     | Required input                          | What happens                                                                                                         | Output                                           |
| ------------------------ | --------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| Quick Website Scan       | URL                                     | Deterministic crawling, axe-core, responsive layout, broken links, dead controls, console/network errors, TLS checks | Website quality findings                         |
| Full AI Application Test | URL and configured AI                   | Discover features, use optional code/requirements, plan and execute authorized browser/API tests                     | Test plan, findings, coverage, regression tests  |
| Frontend E2E             | URL and journey or feature scope        | Execute forms and multi-step user journeys, authentication, visual assertions                                        | Journey results and evidence                     |
| Backend API              | API target or specification             | Discover endpoints, test requests, contracts, authorization and CRUD in approved scope                               | API results and contract violations              |
| Regression               | Saved tests and environment             | Execute versioned suites; propose controlled selector healing                                                        | Pass/fail history and resolved/reopened findings |
| Custom Test              | Natural language goal or selected cases | Generate or execute targeted tests with user-defined fixtures and assertions                                         | Targeted test results                            |

## 5. Project creation and setup

### Basic setup

- Project name and application URL (public, localhost or explicitly authorized private target).
- Environment: local, development, staging or production.
- Allowed domains and excluded paths.
- Testing mode.

### Optional context

- Local repository, GitHub repository or source archive.
- PRD, acceptance criteria and business rules.
- OpenAPI/Swagger or GraphQL schema.
- Encrypted authentication profiles and role-based test accounts.
- Email/SMS OTP test integrations or manual entry.
- Fixtures, seed data, files and setup/cleanup procedures.
- Existing test suites.

### Execution controls

Set page, time, test, tool-call, AI spend and concurrency limits. Default to conservative limits. Production targets default to read-only checks. Local/private targets require scoped network permissions; hosted runners must not have unrestricted private-network access.

If a prerequisite is missing, offer a relevant setup action or a supported alternative mode rather than silently simulating a test.

## 6. Application understanding

BugPilot combines runtime observations, source analysis and product requirements when available.

```mermaid
flowchart TD
    A[Browser discovery] --> D[Application knowledge]
    B[Source repository analysis] --> D
    C[PRD and API specifications] --> D
    D --> E[Features, routes, forms, endpoints and roles]
    E --> F[Feature coverage map]
    F --> G[Test planning]
```

The user can review the discovered application map, edit inferred features, resolve conflicting requirements and identify missing context. Explicit requirements, observations and AI inferences must be distinguishable. Source code describes implementation; it does not automatically establish correct business behavior.

## 7. Test planning and approval

Generate test cases grouped by feature and priority. Each case includes preconditions, test data, steps, expected behavior, assertions, requirement links, risk level and cleanup actions.

The user can approve, edit, reject, regenerate or select cases. Low-risk tests may auto-run under an approved policy. State-changing or destructive actions must follow environment-specific approval rules. If expected behavior is ambiguous, request clarification or mark the result inconclusive.

## 8. Execution and live monitoring

```mermaid
flowchart TD
    A[Approved run] --> B[Prepare environment and fixtures]
    B --> C[Schedule isolated agents]
    C --> D[Browser and form tests]
    C --> E[API and contract tests]
    C --> F[Deterministic quality checks]
    D --> G[Evaluate assertions]
    E --> G
    F --> G
    G --> H[Evidence and execution results]
    H --> I[Cleanup and verification queue]
```

The live run page shows current phase, active agents, completed tests, screenshots, activity, findings, usage, remaining budgets and pending approvals. Parallel agents share budgets but isolate browser sessions and test data.

Run controls: pause, resume, cancel and retry. Checkpoints support recovery without blindly repeating state-changing operations. If authentication or OTP is unavailable, pause for manual intervention or mark affected tests blocked. If a budget is exhausted, save completed results and explain incomplete coverage.

Test states: queued, running, passed, failed, blocked, inconclusive, skipped and cancelled. Run states: queued, preparing, running, awaiting approval, paused, cancelling, cancelled, completed, partially completed and failed.

## 9. Bug verification flow

```mermaid
flowchart TD
    A[Potential failure] --> B[Save original evidence]
    B --> C[Fresh isolated execution context]
    C --> D[Replay with fixtures and expected assertions]
    D --> E{Outcome}
    E -->|Reproduced with valid oracle| F[Verified bug]
    E -->|Inconsistent| G[Intermittent finding]
    E -->|Insufficient evidence| H[Inconclusive or not reproduced]
    E -->|Invalid hypothesis| I[False positive]
    F --> J[Generate regression test]
    J --> K[Execute and confirm meaningful failure]
    K --> L[Attach validated test or report generation failure]
```

A verified finding contains title, severity, affected feature, expected versus actual behavior, reproducible steps, screenshots, optional video, sanitized logs and traces, verification history, requirement links, and regression test status. Source references and root-cause suggestions are included when available and labeled with uncertainty.

## 10. Fix and regression lifecycle

1. Developer reviews the verified finding.
2. Export the report, create a GitHub issue draft, or send structured fix context through MCP.
3. Developer or external coding agent applies an approved fix.
4. BugPilot independently executes the linked regression test.
5. A valid passing result resolves the finding; a reproduced failure keeps it open or reopens it.
6. Save the test into a reusable smoke, functional, API or regression suite.

Self-healing may repair stale selectors or timing issues, but must preserve meaningful assertions. Show healing history and require approval for material behavior changes. A broken test or environment is not proof that a product bug persists.

## 11. Continuous testing

```mermaid
flowchart TD
    A[Git push, deployment, schedule or manual trigger] --> B[Select suite and environment]
    B --> C[Run relevant tests]
    C --> D{Quality gate}
    D -->|Pass| E[Publish passing status]
    D -->|Fail| F[Publish findings and failing status]
    D -->|Blocked or inconclusive| G[Apply configured gate policy]
    F --> H[Fix and retest]
    H --> C
```

Support GitHub Checks, approved issue posting, CI/CD exit codes, JUnit/JSON/Markdown reports, scheduled tests with timezone configuration, notifications and overlapping-run prevention. Git-aware selection should explain which tests were selected and why; allow full-suite fallback.

## 12. MCP and IDE workflow

Developer asks an MCP-compatible coding agent to test an application. The agent connects to BugPilot, creates or selects a project, requests a plan or run, receives a run ID, polls status and retrieves verified findings. After the developer approves and applies fixes, the agent requests independent regression execution.

MCP, CLI and dashboard share authorization, budgets, environment policies and persistent state. BugPilot does not automatically edit application code unless a separately approved editing workflow is enabled.

## 13. Information architecture

### Workspace navigation

| Screen       | Primary purpose                                    |
| ------------ | -------------------------------------------------- |
| Overview     | Project health, recent runs and important findings |
| Projects     | Create and manage applications                     |
| Runs         | Live and historical executions                     |
| Findings     | Cross-project bug triage                           |
| Test Suites  | Reusable test management                           |
| Integrations | GitHub, MCP, CI/CD, AI and notification providers  |
| Settings     | Workspace, members, roles, budgets and audit logs  |

### Project navigation

Group related features to avoid an overwhelming sidebar.

| Group       | Screens                                                             |
| ----------- | ------------------------------------------------------------------- |
| Understand  | Overview, Application Map, Requirements, Coverage                   |
| Test        | Test Plans, Test Cases, Test Suites, Runs                           |
| Investigate | Findings, Evidence, Verification History                            |
| Configure   | Environments, Authentication, Fixtures, Schedules, Project Settings |

## 14. Main screen behavior

| Screen           | Primary action                 | Important content                                          |
| ---------------- | ------------------------------ | ---------------------------------------------------------- |
| Landing          | Start testing                  | Product promise, supported workflows                       |
| Onboarding       | Create first project           | Readiness and optional AI setup                            |
| Project overview | New run                        | Recent results, verified bugs, coverage gaps               |
| New run          | Start or generate plan         | Mode, environment, scope, budgets                          |
| Application map  | Inspect feature                | Routes, actions, API endpoints and linked tests            |
| Requirements     | Review requirements            | Source, version, acceptance criteria and inferred rules    |
| Test plan        | Approve and execute            | Prioritized cases, assertions and risk                     |
| Live run         | Pause/resume or cancel         | Progress, evidence, active agents, approvals               |
| Findings         | Review verified bugs           | Severity, status, search and filters                       |
| Finding detail   | Verify again or run regression | Reproduction, evidence, fix context and issue link         |
| Test suites      | Run suite                      | Versions, results, flaky tests and healing history         |
| Coverage         | Generate missing tests         | Observed feature/route/API and requirement coverage        |
| Environments     | Configure target               | Allowed domains, authentication profiles and risk policies |
| Fixtures         | Manage test data               | Scoped setup, teardown and test accounts                   |
| Schedules        | Create schedule                | Frequency, timezone, suite and notifications               |
| Settings         | Manage workspace               | Permissions, security, integrations and retention          |

Coverage percentages must use real denominators; distinguish observed route coverage from requirement and instrumented code coverage. Unknown coverage should remain unknown.

## 15. Example user journey

A developer connects a local e-commerce app and its requirements document. BugPilot discovers registration, login, catalog, cart, checkout and order history. It generates frontend and API tests, including a requirement that a coupon can only be applied once per order.

In an authorized staging environment, a test finds that applying a synthetic coupon twice incorrectly reduces the total. BugPilot repeats the scenario in a fresh context, captures evidence and validates a regression test that fails for the expected reason. The developer fixes the checkout logic, reruns the test and receives a passing result. The finding is resolved and its regression test is added to the CI suite.

This is an illustrative target workflow, not a claim about a real BugPilot run.

## 16. Workspaces and deployment experience

Personal users can run BugPilot locally using Docker. Teams can share projects through role-based workspaces with backend-enforced permissions, audit logs and isolated artifacts. Hosted deployment requires secure runners, tenant isolation, backup/recovery, monitoring and verified security controls. Private applications should use authenticated local runners or explicitly authorized connectivity.

No secret, OTP, credential or unapproved repository content should be exposed in AI requests or evidence. Browser and API actions must respect target scope and approved execution policies.

## 17. Product acceptance criteria

- A first-time user can launch a deterministic scan with only an authorized URL.
- AI testing can combine source code, requirements and runtime observations into editable test plans.
- Browser, form, API and contract tests execute real assertions.
- Authentication, OTP, fixtures and parallel execution work with appropriate isolation.
- Verified bugs require meaningful independent reproduction and evidence.
- Generated regression tests are validated and reusable; healing preserves assertions.
- Runs can pause, resume, cancel and enforce shared limits.
- Users can understand findings, coverage and blockers without reading raw worker logs.
- MCP, CLI, GitHub, CI/CD and schedules use the same authoritative testing engine.
- Team permissions, audit logs and deployment controls are enforced and tested.
- No mock results, fabricated coverage or unverified production-readiness claims appear in the real product.

## 18. Scope and implementation note

This document specifies the desired future product experience, covering all capabilities in the requested BugPilot/TestSprite comparison. It is not an audit of the current repository. The testing modes, navigation grouping, approval defaults and status names are proposed product decisions. The implementation agent should reconcile them with existing routes and schemas, preserve working behavior, repair existing automated tests, and distinguish implemented features from live-verified capabilities.
