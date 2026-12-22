# User flows

Where things are in the dashboard, and what happens at each step.

## First scan

1. Sign in with your email address and password. The first person on a new installation creates the account of the operator. Everybody else gets a link to choose a password.
2. Without runs, **Overview** shows an address field and whether the database, queue, worker and browser answer.
3. Enter an address and choose **Start scan**. The project is created and named after the site.
4. The run page shows the browser, the pages found and each check as it happens. A message appears when a run ends, also on other pages.
5. Open a finding for expected and actual behavior, steps and pictures. **Watch it happen** plays a video of the defect, if it is one that can be seen.

Later scans start with **New run**. Choosing **Custom** adds checks, limits, a login, recordings and paths to skip.

A full website test works on one flow at a time. When a flow cannot be finished, the run stops there, shows **Stopped at a flow** and says why. Tick **Go on when a flow cannot be finished** to test the others anyway.

While a run works, its **Live** tab shows BugPilot's browser. Pictures are not kept.

**Ask me to sign in when the site needs it** is on by default. If the first page is a login, the run waits up to 5 minutes (90 seconds if the site only offers a login). The person clicks and types in the live browser, ticks boxes there, and presses **I am signed in**. BugPilot opens the site again with that login to see that it works, and then tests the pages behind it. The login is deleted when the run ends, unless **Keep this login for later runs** is ticked. If nobody signs in, the run goes on as a visitor and says so.

## From a finding to a fix

1. On the finding, choose **Save as test**.
2. Fix the code. **Fix details** downloads the evidence and the test as JSON, and agents can read the same over MCP.
3. Choose **Check again**. When the test passes, the finding becomes resolved. When it fails later, the finding comes back as reopened.
4. A person can also mark a finding as ignored or as a false positive, with a reason.

**Prompt for failing tests**, on the run and on each flow and test, gives one text about the tests that did not pass, for a coding agent or a developer: steps, expected and actual behavior, and what to do. It tells a defect of the application from a test that could not be carried out. Typed passwords are left out.

## Teach BugPilot the application

In a project, under **Understand**:

1. **Requirements**: add PDF, Word, Markdown, text or JSON. Rules are taken word for word and wait for acceptance.
2. **Source code**: upload a ZIP, read a GitHub repository, or run `bugpilot source`. Only names and places of pages and endpoints are stored.
3. **API specifications**: add an OpenAPI file. Tests are generated from it, and a newer version is compared with the last one.
4. **App map** joins all of this with what the browser saw, and shows what has no test. Choose items and create test drafts from them.

## Write and run tests

1. In a project, under **Test**, write a browser, API or page test, or review drafts. Only approved tests run with the others.
2. Add an environment for each place the application runs. Secrets are stored encrypted and never shown again.
3. Group tests into suites. **Test suites** in the main menu shows the suites of every project with their last result.
4. Start them from there, or with **New run**. Tests that change data ask for permission first.
5. Failed tests are repeated once. A test that passes the second time is marked unstable, not failed.
6. When a button or field moved, BugPilot proposes a new way to find it. A person accepts or rejects the proposal.

## Codes and logins

- An environment holds logins: a token, a user name and password, a saved browser session, or a test that signs in.
- A step can read a one-time code from a Mailpit mailbox, work it out from an authenticator secret, or ask a person. The run page then shows a field for the code.

## Automate

- **Schedules**: daily, weekdays, weekly, every few hours, or cron, in a time zone. A schedule does not start while its last run is still going.
- **Notifications**: Slack or a signed webhook, for every run or only for bad news.
- **CI**: `bugpilot test "Shop" --suite "Smoke test"` ends with 0 passed, 1 problems found, 2 wrong use, 3 no answer. Examples are in [examples](examples).

## Work together

1. **Settings → Workspaces**: create a workspace and invite people with a link. Each link works once and expires.
2. Move a project into the workspace.
3. Roles: viewers look; developers run and write drafts; QA engineers also approve; administrators also configure environments, schedules and members; owners also manage owners.

## When something is missing

| Missing            | What the dashboard does                                      |
| ------------------ | ------------------------------------------------------------ |
| AI model           | Names the missing setting, and offers a quick scan instead   |
| Approved API tests | Links to the drafts, or to adding a specification            |
| Permission         | Hides or explains the action. The API refuses it in any case |
| Worker             | Says so on Overview and Settings. Runs wait in the queue     |
