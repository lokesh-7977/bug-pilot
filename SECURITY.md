# Local preview security boundary

Roles, secrets, permissions to change data and the use of AI are described in [docs/SECURITY.md](docs/SECURITY.md).

This release is for a trusted operator, and users that operator trusts, testing sites they own or have permission to test. Do not expose it publicly or provide it to untrusted tenants.

Implemented controls: fail-closed API token configuration, authenticated project/run/event/artifact routes, explicit synthetic-input authorization, an optional operator allowlist of sites (`ALLOWED_ORIGINS`, where `*` means every site), page navigation limited to the tested site, blocked WebSockets and service workers, fresh browser contexts, disabled downloads, bounded execution, unknown/repeated model-action rejection, and literal-only regression generation. Provider calls require a key plus `ALLOW_MODEL_CALLS=true`.

All traffic of the tested browser goes through a SOCKS5 proxy in the worker (`egress.py`). It resolves each name itself, decides on the resulting address, and connects to that same address, so redirects and names that change their address are covered. Pages may load parts from public addresses, because most sites need them. A page reaches a private address only on the host being tested, and only when that host was private at the start of the run. Link-local addresses, which include cloud credential services, and BugPilot's own PostgreSQL, Redis and Qdrant are always refused. Playwright routing also keeps the page itself on the tested site; `www.` and a move between `http` and `https` count as the same site. In Compose, the demo is on an `internal` network with no route to other services.

A site with an invalid certificate is still tested, and the certificate is reported as a defect. Only the key seen at the start is accepted, for that run. A saved login is sent to such a public site only when the certificate has merely expired.

Discovery opens declared tabs, menus, dialogs and disclosures without submission permission. While it does, every request other than GET, HEAD and OPTIONS is blocked, and controls with destructive names are skipped. A GET request with side effects is not prevented. When submissions are authorized, discovery also fills forms that have a Next button with synthetic values to find the fields of later steps, under the same write block.

Generated regression tests are compiled from typed steps recorded during a replay; page text and model output can only appear as quoted literals. Each test runs once in a child process that receives no API token, provider key or database URL. Set `EXECUTE_REGRESSIONS=false` to disable this.

Playwright traces are off by default, contain page content and synthetic form values, and are never recorded for runs that use a saved session.

Known limits: the worker process has general outbound network access, because it calls the model provider; only the browser goes through the proxy. Chromium runs without its own sandbox, in the container that also holds the API token, the provider key and the database URL. A hostile site that exploits Chromium could reach those, so add only sites you trust. Nothing verifies that a person owns the site they add; the dashboard only asks them to confirm before forms are submitted. Set `ALLOWED_ORIGINS` to a list of addresses to limit what may be tested.

Only synthetic fixtures are supported. Password inputs are masked in screenshots, but arbitrary application text is not a complete secret-redaction boundary. Do not supply real credentials or sensitive pages. A page can lie about acceptance in its DOM; findings are UI contract observations, not proof that backend state changed. Prompt-injection immunity is not claimed.

`API_TOKEN` identifies the operator, who can see every project. The operator can create users with `POST /users`; each receives a separate token that is shown once and stored only as a SHA-256 hash. A user can access only projects they own, and other projects are reported as not found. Deciding or executing GitHub actions is limited to the operator because they use the operator's GitHub token. Creating, changing and deciding resources is recorded in `GET /audit-log`. `DELETE /users/{id}` revokes a token immediately. User tokens expire after 90 days unless another period of up to 365 days is chosen, and `POST /users/{id}/token` replaces one.

The dashboard holds a signed-in token only in an encrypted, `HttpOnly`, `SameSite=Strict` cookie, for 12 hours, and refuses API calls from other origins. Set `WEB_SESSION_SECRET` in its environment to keep people signed in across restarts.

`API_TOKEN` itself does not expire. Authenticated requests are limited for each caller, 300 a minute by default, counted separately in each API process; requests without a valid token are not limited. There is no SSO, password login, TLS termination, or secret manager. Users share one worker, one browser image, one origin allowlist, and one model budget configuration, so this separates cooperating users; it is not isolation between hostile tenants. Compose development database credentials are intentionally local-only.

For a security issue, report privately to the repository owner through their established security channel. Do not include credentials, personal data, or exploit details in a public issue.
