# Production readiness

**Verdict: not ready for production.** Ready for local use against disposable applications by an operator and people that operator trusts.

## Blocking

| Gap                                                                | Needed                                                                |
| ------------------------------------------------------------------ | --------------------------------------------------------------------- |
| AI was measured only on the small demo application                 | Runs on several unfamiliar applications, with false positives counted |
| No load, restore or security test has been done                    | Results of each, and fixes for what they find                         |
| No TLS or SSO; anonymous requests are not rate limited             | An identity-aware proxy or equivalent                                 |
| Compose uses a fixed database password; Redis and Qdrant have none | Credentials from a secret manager                                     |
| The worker has general outbound access                             | An egress allowlist for the model provider and authorized targets     |
| Chromium runs in the same container that holds worker credentials  | A separate, disposable browser sandbox for each run                   |
| Artifacts and sessions are on a local volume                       | Shared encrypted storage with backups                                 |
| Any site can be added, without proof of ownership                  | A reviewed process that verifies ownership of public targets          |

## Ready for local use

| Area         | State                                                                                                                 |
| ------------ | --------------------------------------------------------------------------------------------------------------------- |
| Deployment   | One image, migrations, health checks, reduced container privileges                                                    |
| Tests        | Python and frontend tests pass; see [TESTING.md](TESTING.md)                                                          |
| Run control  | Pause, resume, cancel and worker loss verified live                                                                   |
| Side effects | Submissions need explicit permission and are never replayed when the result is unknown                                |
| Access       | Roles and workspaces checked by the API, with expiring tokens and request limits; suitable for cooperating users only |
| Network      | Browser pinned to the target; tested application isolated on an internal network                                      |
| Cost         | Model calls off by default, with call, token and time limits                                                          |
| Operations   | JSON logs, metrics endpoint, audit log, artifact retention                                                            |

## Known limitations

- **Interface coverage:** Chromium only. No drag and drop, canvas, cross-origin or `srcdoc` iframes, or multi-step forms whose next step needs a server write.
- **Findings:** results describe the interface, not stored data. A message the application shows in an unrecognized way is `inconclusive`. Automated accessibility checks do not establish compliance.
- **Read-only exploration:** writes are blocked, but a GET request with side effects is not prevented.
- **Interrupted runs:** results that were not stored before a worker was lost appear only in the event log. The run is not resumed.
- **Capacity:** one run at a time per worker. Two workers were tested together on one machine; larger deployments were not.
- **Data removal:** `DELETE /projects/{id}` is permanent and has no undo. Backups are not affected by it.
- **Observability:** no OpenTelemetry traces or alerting.
- **Cost figures:** estimates from the configured rate, not billed amounts.
