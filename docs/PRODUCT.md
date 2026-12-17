# Product

BugPilot tests web applications and reports only what it can show. It opens a site in a real browser, sends requests to its API, repeats every problem it finds, and turns confirmed problems into tests that tell you when the fix works.

It is for developers and QA engineers who test sites they own or have permission to test. It runs on your own computer with Docker. It is **not ready for public hosting**; see [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

The full product flow is in [PRODUCT_FLOW.md](PRODUCT_FLOW.md), and what works today in [FEATURE_MATRIX.md](FEATURE_MATRIX.md).

## The loop

Find a problem → repeat it in a fresh browser → save it as a test → fix the code → run the test again → the finding is resolved → run the test in CI and on a schedule.

## Kinds of run

| Run                | What it does                                                                      | Needs               |
| ------------------ | --------------------------------------------------------------------------------- | ------------------- |
| Quick website scan | Checks pages for errors, dead links, accessibility, phone layout and speed        | An address          |
| Full website test  | Opens every kind of page, clicks the controls, uses every field, sends every form | Permission to write |
| User journey       | An AI model tries to reach a goal; the way there becomes a draft test             | AI model            |
| API test           | Runs saved API tests, for example those generated from an OpenAPI file            | Approved API tests  |
| Regression test    | Runs all approved tests or a suite again                                          | Approved tests      |
| Custom             | The scan with its own checks, limits, login, skipped paths and recordings         | An address          |

## Principles

- **No claim without evidence.** A finding is called verified only when the same check fails again in a fresh browser.
- **A missing answer is not a pass.** Blocked and inconclusive results are shown and counted apart from passed ones.
- **AI proposes, code and people decide.** A model chooses from what the browser observed. It cannot run code, open other sites, or approve its own tests. Tests it writes start as drafts.
- **Looking is the default.** Changing data needs a permission for each run, and the environment has to allow it. Production environments only allow looking unless someone changes that.
- **Useful without AI.** Scans, saved tests, API tests, schedules and CI need no model and cost nothing.
- **Sources stay apart.** What documents say, what the code contains, what the browser saw and what a model suggested are labelled differently.
- **Percentages have a denominator.** Coverage counts known pages, endpoints and accepted requirements. It is never a measure of executed source code.

## Words

| Word        | Meaning                                                                           |
| ----------- | --------------------------------------------------------------------------------- |
| Project     | One web application with everything known about it                                |
| Environment | Where tests run: an address, variables, secrets, logins and what is allowed there |
| Test        | Saved steps, requests or page checks with expected results and versions           |
| Suite       | Tests that run together                                                           |
| Run         | One execution of a scan, a journey or saved tests                                 |
| Finding     | One defect, across all runs that saw it                                           |
| Workspace   | People who share projects, with a role for each person                            |
