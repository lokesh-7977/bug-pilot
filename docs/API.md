# API

## Evaluation history

Append /{job_id} for one report, or /{job_id}/export/{kind} for a JSON, CSV, Markdown or JUnit attachment. Use lowercase format names. The remote CLI accepts bugpilot eval start PROJECT --dataset validation, bugpilot eval history PROJECT, bugpilot eval status PROJECT JOB and bugpilot eval cancel PROJECT JOB. These commands use the existing server credentials. Local evaluation commands take report paths.

Project routes under /projects/{project_id}/v1/evaluations require QA, administrator or owner access. GET returns up to 50 jobs, latest first. POST with the dataset query parameter starts a deterministic job. Choose development, validation, holdout, adversarial or all. HTTP 202 returns the queued job. A second active request gets 409. POST to the same path with /{job_id}/cancel appended to cancel pending publication. Use GET to poll. A completed report contains case IDs, timings and component scores. No ground truth is returned.

Import an array of CaseInput objects with bugpilot import-tests PROJECT FILE. Each successful API request creates a draft and prints its ID. Import is sequential. Keep the IDs if a later record fails.

The API listens on `http://127.0.0.1:8000`. The dashboard, the command line and the MCP server all use it, and it alone decides who may do what.

- **Interactive reference:** `http://127.0.0.1:8000/docs`. The same description is in `apps/web/generated/openapi.json`; refresh it with `pnpm contracts`.
- **Sign in:** send `Authorization: Bearer <token>`. Make the token in the dashboard under Settings, Account. `/health`, `/ready`, `/setup`, `/sign-in`, `/password` and `/join` need none. A token cannot change accounts or saved keys; a person has to sign in for that.
- **Errors:** `{"detail": ...}` with 401 for a missing or wrong token, 403 for a role that may not do this, 404 for anything you cannot see, 409 for a conflict with the current state, 422 for wrong input, and 429 above the request limit.
- **Long work:** starting a run answers with its id at once. Poll `GET /runs/{run_id}/summary`, or read `GET /runs/{run_id}/events` as server-sent events. `Last-Event-ID` continues after the last one received.

## Start a scan

```sh
curl -s localhost:8000/runs -H "Authorization: Bearer $BUGPILOT_TOKEN" -H "Content-Type: application/json" \
  -d '{"project_id": "<id>", "objective": "Quick website scan", "exclude_paths": ["/admin"]}'
```

## Run a suite and judge it

```sh
curl -s localhost:8000/test-runs -H "Authorization: Bearer $BUGPILOT_TOKEN" -H "Content-Type: application/json" \
  -d '{"project_id": "<id>", "suite_id": "<id>"}'
curl -s "localhost:8000/runs/<run id>/gate?fail_on=high" -H "Authorization: Bearer $BUGPILOT_TOKEN"
```

## Webhooks that BugPilot sends

A notification is a JSON `POST`. When the channel has a secret, it is signed with HMAC-SHA256, so the receiver can check that it is genuine.

## Endpoints

### Projects and knowledge

| Method | Path                                          | Purpose                 |
| ------ | --------------------------------------------- | ----------------------- |
| GET    | `/projects`                                   | Projects                |
| POST   | `/projects`                                   | Create project          |
| GET    | `/projects/{project_id}`                      | Get project             |
| PATCH  | `/projects/{project_id}`                      | Rename project          |
| DELETE | `/projects/{project_id}`                      | Remove project          |
| POST   | `/projects/{project_id}/workspace`            | Move project            |
| DELETE | `/projects/{project_id}/knowledge`            | Delete knowledge        |
| GET    | `/projects/{project_id}/knowledge`            | List knowledge          |
| POST   | `/projects/{project_id}/knowledge`            | Add knowledge           |
| GET    | `/projects/{project_id}/sessions`             | Saved sessions          |
| POST   | `/projects/{project_id}/sessions`             | Add session             |
| DELETE | `/projects/{project_id}/sessions/{reference}` | Remove session          |
| GET    | `/projects/{project_id}/knowledge/search`     | Retrieve knowledge      |
| GET    | `/projects/{project_id}/tests`                | List cases              |
| POST   | `/projects/{project_id}/tests`                | Add case                |
| GET    | `/projects/{project_id}/healing`              | Healing                 |
| GET    | `/projects/{project_id}/suites`               | Suites                  |
| POST   | `/projects/{project_id}/suites`               | Add suite               |
| GET    | `/projects/{project_id}/environments`         | List environments       |
| POST   | `/projects/{project_id}/environments`         | Add environment         |
| GET    | `/projects/{project_id}/contracts`            | Contracts               |
| POST   | `/projects/{project_id}/contracts`            | Add contract            |
| POST   | `/contracts/{contract_id}/tests`              | Generate contract tests |
| DELETE | `/contracts/{contract_id}`                    | Delete contract         |
| GET    | `/projects/{project_id}/schedules`            | Schedules               |
| POST   | `/projects/{project_id}/schedules`            | Add schedule            |
| GET    | `/projects/{project_id}/notifications`        | Channels                |
| POST   | `/projects/{project_id}/notifications`        | Add channel             |
| GET    | `/projects/{project_id}/requirements`         | Requirements            |
| POST   | `/projects/{project_id}/requirements`         | Create requirement      |
| PATCH  | `/requirements/{requirement_id}`              | Update requirement      |
| DELETE | `/requirements/{requirement_id}`              | Delete requirement      |
| POST   | `/projects/{project_id}/requirements/review`  | Review requirements     |
| POST   | `/projects/{project_id}/documents`            | Import document         |
| DELETE | `/projects/{project_id}/documents`            | Delete document         |
| GET    | `/projects/{project_id}/source`               | Source snapshot         |
| POST   | `/projects/{project_id}/source`               | Analyse archive         |
| DELETE | `/projects/{project_id}/source`               | Delete source           |
| POST   | `/projects/{project_id}/source/github`        | Analyse repository      |
| GET    | `/projects/{project_id}/map`                  | Application map         |
| PATCH  | `/projects/{project_id}/map`                  | Edit map                |
| POST   | `/projects/{project_id}/map/tests`            | Propose tests           |
| POST   | `/projects/{project_id}/plan/suggest`         | Suggest tests           |

### Runs

| Method | Path                                                   | Purpose               |
| ------ | ------------------------------------------------------ | --------------------- |
| GET    | `/runs`                                                | Runs                  |
| POST   | `/runs`                                                | Create run            |
| GET    | `/runs/summaries`                                      | Run summaries         |
| GET    | `/runs/{run_id}`                                       | Get run               |
| GET    | `/runs/{run_id}/summary`                               | Run summary           |
| GET    | `/runs/{run_id}/forms`                                 | Run forms             |
| GET    | `/runs/{run_id}/datasets`                              | Run datasets          |
| GET    | `/runs/{run_id}/findings`                              | Run findings          |
| PATCH  | `/runs/{run_id}/findings/{finding_id}`                 | Review finding        |
| GET    | `/runs/{run_id}/app-map`                               | Run app map           |
| GET    | `/runs/{run_id}/audit`                                 | Run audit             |
| GET    | `/runs/{run_id}/scenarios`                             | Run scenarios         |
| GET    | `/runs/{run_id}/coverage`                              | Run coverage          |
| POST   | `/runs/{run_id}/cancel`                                | Cancel                |
| POST   | `/runs/{run_id}/pause`                                 | Pause                 |
| POST   | `/runs/{run_id}/resume`                                | Resume                |
| POST   | `/runs/{run_id}/findings/{finding_id}/issue-proposals` | Create issue proposal |
| GET    | `/runs/{run_id}/events`                                | Events                |
| GET    | `/runs/{run_id}/report`                                | Report                |
| GET    | `/runs/{run_id}/artifacts/{name}`                      | Artifact              |
| GET    | `/runs/{run_id}/test-prompt`                           | Failing test prompt   |
| POST   | `/test-runs`                                           | Run tests             |
| POST   | `/journeys`                                            | Start journey         |
| POST   | `/runs/{run_id}/again`                                 | Run again             |
| GET    | `/runs/{run_id}/inputs`                                | Run inputs            |
| POST   | `/runs/{run_id}/inputs/{input_id}`                     | Answer input          |
| GET    | `/runs/{run_id}/tests`                                 | Run results           |
| GET    | `/runs/{run_id}/export/{kind}`                         | Export run            |
| GET    | `/runs/{run_id}/gate`                                  | Quality gate          |

### Tests, suites and environments

| Method | Path                                          | Purpose            |
| ------ | --------------------------------------------- | ------------------ |
| GET    | `/tests/{case_id}`                            | Get case           |
| PATCH  | `/tests/{case_id}`                            | Update case        |
| DELETE | `/tests/{case_id}`                            | Delete case        |
| GET    | `/tests/{case_id}/versions`                   | Case versions      |
| POST   | `/tests/{case_id}/versions/{version}/restore` | Restore version    |
| GET    | `/tests/{case_id}/code`                       | Case code          |
| GET    | `/tests/{case_id}/results`                    | Case results       |
| DELETE | `/tests/{case_id}/pictures`                   | Reset pictures     |
| POST   | `/healing/{event_id}/decision`                | Decide healing     |
| GET    | `/suites`                                     | All suites         |
| PUT    | `/suites/{suite_id}`                          | Update suite       |
| DELETE | `/suites/{suite_id}`                          | Delete suite       |
| PUT    | `/environments/{environment_id}`              | Update environment |
| DELETE | `/environments/{environment_id}`              | Delete environment |

### Findings and approvals

| Method | Path                                 | Purpose            |
| ------ | ------------------------------------ | ------------------ |
| GET    | `/approvals`                         | Approvals          |
| POST   | `/approvals/{approval_id}/decision`  | Decide approval    |
| POST   | `/approvals/{approval_id}/execute`   | Execute approval   |
| POST   | `/approvals/{approval_id}/reconcile` | Reconcile approval |
| GET    | `/findings`                          | Findings           |
| GET    | `/findings/{finding_id}`             | Get finding        |
| PATCH  | `/findings/{finding_id}`             | Update finding     |
| POST   | `/findings/{finding_id}/test`        | Save finding test  |
| POST   | `/findings/{finding_id}/verify`      | Verify finding     |
| GET    | `/findings/{finding_id}/fix-context` | Fix context        |

### Automation

| Method | Path                               | Purpose         |
| ------ | ---------------------------------- | --------------- |
| PUT    | `/schedules/{schedule_id}`         | Update schedule |
| DELETE | `/schedules/{schedule_id}`         | Delete schedule |
| POST   | `/schedules/{schedule_id}/run`     | Run schedule    |
| PUT    | `/notifications/{channel_id}`      | Update channel  |
| DELETE | `/notifications/{channel_id}`      | Delete channel  |
| POST   | `/notifications/{channel_id}/test` | Test channel    |

### People

| Method | Path                                                     | Purpose                         |
| ------ | -------------------------------------------------------- | ------------------------------- |
| GET    | `/setup`                                                 | Is there an operator yet        |
| POST   | `/setup`                                                 | Create the operator, once       |
| POST   | `/sign-in`                                               | Sign in with email and password |
| POST   | `/sign-out`                                              | End this session                |
| POST   | `/password`                                              | Choose a password with a link   |
| GET    | `/me`                                                    | Me                              |
| PATCH  | `/me`                                                    | Change name or email            |
| POST   | `/me/password`                                           | Change password                 |
| GET    | `/me/tokens`                                             | Access tokens                   |
| POST   | `/me/tokens`                                             | Make an access token            |
| DELETE | `/me/tokens/{token_id}`                                  | Revoke an access token          |
| GET    | `/users`                                                 | Users                           |
| POST   | `/users`                                                 | Add a person                    |
| POST   | `/users/{user_id}/password-link`                         | New password link               |
| DELETE | `/users/{user_id}`                                       | Deactivate user                 |
| GET    | `/workspaces`                                            | Workspaces                      |
| POST   | `/workspaces`                                            | Create workspace                |
| PATCH  | `/workspaces/{workspace_id}`                             | Update workspace                |
| DELETE | `/workspaces/{workspace_id}`                             | Delete workspace                |
| GET    | `/workspaces/{workspace_id}/members`                     | Members                         |
| PATCH  | `/workspaces/{workspace_id}/members/{user_id}`           | Update member                   |
| DELETE | `/workspaces/{workspace_id}/members/{user_id}`           | Remove member                   |
| GET    | `/workspaces/{workspace_id}/invitations`                 | Invitations                     |
| POST   | `/workspaces/{workspace_id}/invitations`                 | Invite                          |
| DELETE | `/workspaces/{workspace_id}/invitations/{invitation_id}` | Withdraw invitation             |
| POST   | `/join`                                                  | Join                            |
| GET    | `/audit-log`                                             | Audit log                       |

### Keys

| Method | Path                  | Purpose                      |
| ------ | --------------------- | ---------------------------- |
| GET    | `/connections`        | Saved keys, without the keys |
| PUT    | `/connections/ai`     | Save the AI model and key    |
| PUT    | `/connections/github` | Save the GitHub token        |
| PUT    | `/connections/qdrant` | Save the Qdrant key          |
| DELETE | `/connections/{name}` | Delete a saved key           |

### System

| Method | Path               | Purpose         |
| ------ | ------------------ | --------------- |
| GET    | `/health`          | Health          |
| GET    | `/ready`           | Ready           |
| GET    | `/capabilities`    | Capabilities    |
| GET    | `/status`          | System status   |
| GET    | `/metrics/summary` | Metrics summary |
| GET    | `/ai/check`        | Check ai        |
