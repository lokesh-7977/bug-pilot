# Security model

## Evaluation and links

Only QA, administrators and owners may query or launch evaluations. Reports contain IDs and scores. The local CLI is a privileged workspace tool with direct filesystem access. Keep benchmark labels outside prompt inputs and knowledge indexes. Production deployments need a separate protected holdout store.

External link checking defaults off. EXTERNAL_LINK_ORIGINS accepts explicit comma-separated HTTPS origins controlled by the operator. The normal scope policy must also allow them. The link auditor skips query strings and known unsafe paths, uses a fresh HEAD client without browser cookies, and does not follow redirects. Use trusted destinations and network egress controls. An unavailable link is not proof of a broken link.

[SECURITY.md](../SECURITY.md) in the main folder describes the network boundary, browser isolation and tokens in detail, and says how to report a problem. This page lists who may do what, where secrets are, and what is not protected.

**BugPilot is for people who trust each other, on a computer they control. Do not expose it to the internet.**

## What may change data

A test that changes data runs only when all of these allow it:

1. The test is approved.
2. The environment allows changes. A new environment does not.
3. The person starting the run allowed changes for this run.
4. For tests that delete or pay, a second permission for the run. These never run in an environment marked as production.

The risk of a test is worked out from its steps. A person can raise it but not lower it below what the steps show. Without permission, the browser also refuses every request other than GET, HEAD and OPTIONS. A GET request that changes something is not prevented; use skipped paths for such pages.

## Roles

| Role          | May                                                        |
| ------------- | ---------------------------------------------------------- |
| Viewer        | Look                                                       |
| Developer     | Also run tests and write drafts                            |
| QA engineer   | Also approve tests, requirements and healing               |
| Administrator | Also configure environments, logins, schedules and members |
| Owner         | Also manage owners and delete the workspace                |

The API checks the role on every request. A changing endpoint without a listed permission needs the strictest one, and a test fails when such an endpoint is added. Projects of others answer "not found".

## Secrets

| Secret                                                 | Where                                                                              |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| AI keys, GitHub token, Qdrant key                      | Encrypted in the database. The dashboard shows only the last four characters       |
| Environment secrets, saved sessions, webhook addresses | Encrypted with `SESSION_STATE_ENCRYPTION_KEY`. They can be replaced, not read back |
| Tokens of people                                       | Only a SHA-256 hash                                                                |
| Token of a signed-in person                            | Encrypted cookie that page code cannot read                                        |
| One-time codes                                         | Only for the run. Removed from logs, steps and reports                             |

- Login headers are sent only to the tested site. Redirects to other sites do not receive them.
- What a person types while signing in before a run is encrypted until the browser has it, then deleted. BugPilot does not ask for a sign-in when the site's certificate is wrong in any way other than its date.
- People who may view a run can also see its live browser, including what it shows while somebody signs in. Password fields show dots.
- Recordings can show what is on the page. Scans record only the repetition of a defect, and keep that video in the database. Traces are off by default, and password fields are masked in pictures. Other text on a page is not recognised as secret.

## AI

- A model receives the goal, matching parts of documents, and visible text of the tested pages. It never receives secrets or source code.
- Text from pages, documents and code is passed as data. The model answers in a fixed form, and code checks every answer against what the browser saw. This limits prompt injection; it does not rule it out.
- Each call is reserved against the limit of the run and the workspace before it is sent.

## Not protected

- Chromium runs in the worker container, which also holds keys. A hostile site that breaks out of Chromium could read them. Test only sites you trust.
- The worker can reach the internet, because it calls the AI provider.
- Nobody checks that a person owns the site they add.
- No single sign-on, no second factor, no TLS.
- No outside security review has taken place.
