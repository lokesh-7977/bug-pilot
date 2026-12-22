# Local preview security boundary

Roles, secrets, permissions to change data and the use of AI are described in [docs/SECURITY.md](docs/SECURITY.md).

This release is for a trusted operator, and users that operator trusts, testing sites they own or have permission to test. Do not expose it publicly or provide it to untrusted tenants.

Implemented controls: sign-in with email and password, authenticated project/run/event/artifact routes, explicit synthetic-input authorization, an optional operator allowlist of sites (`ALLOWED_ORIGINS`, where `*` means every site), page navigation limited to the tested site, blocked WebSockets and service workers, fresh browser contexts, disabled downloads, bounded execution, unknown/repeated model-action rejection, and literal-only regression generation. Provider calls require a saved key and the permission for paid requests, both under Integrations.

All traffic of the tested browser goes through a SOCKS5 proxy in the worker (`egress.py`). It resolves each name itself, decides on the resulting address, and connects to that same address, so redirects and names that change their address are covered. Pages may load parts from public addresses, because most sites need them. A page reaches a private address only on the host being tested, and only when that host was private at the start of the run. Link-local addresses, which include cloud credential services, and BugPilot's own PostgreSQL, Redis and Qdrant are always refused. Playwright routing also keeps the page itself on the tested site; `www.` and a move between `http` and `https` count as the same site. In Compose, the demo is on an `internal` network with no route to other services.

A site with an invalid certificate is still tested, and the certificate is reported as a defect. Only the key seen at the start is accepted, for that run. A saved login is sent to such a public site only when the certificate has merely expired.

Discovery opens declared tabs, menus, dialogs and disclosures without submission permission. While it does, every request other than GET, HEAD and OPTIONS is blocked, and controls with destructive names are skipped. A GET request with side effects is not prevented. When submissions are authorized, discovery also fills forms that have a Next button with synthetic values to find the fields of later steps, under the same write block.

Generated regression tests are compiled from typed steps recorded during a replay; page text and model output can only appear as quoted literals. Each test runs once in a child process that receives no provider key, encryption key or database URL. Set `EXECUTE_REGRESSIONS=false` to disable this.

Playwright traces are off by default, contain page content and synthetic form values, and are never recorded for runs that use a saved session.

Known limits: the worker process has general outbound network access, because it calls the model provider; only the browser goes through the proxy. Chromium runs without its own sandbox, in the container that also holds the encryption key and the database URL. A hostile site that exploits Chromium could reach those, so add only sites you trust. Nothing verifies that a person owns the site they add; the dashboard only asks them to confirm before forms are submitted. Set `ALLOWED_ORIGINS` to a list of addresses to limit what may be tested.

Only synthetic fixtures are supported. Password inputs are masked in screenshots, but arbitrary application text is not a complete secret-redaction boundary. Do not supply real credentials or sensitive pages. A page can lie about acceptance in its DOM; findings are UI contract observations, not proof that backend state changed. Prompt-injection immunity is not claimed.

People sign in with an email address and a password. Passwords have at least 10 characters and are stored as Argon2id hashes. The first person who opens a new installation creates the account of the operator, who can see every project, so do that before others can reach it. The operator adds people under Settings; each gets a link to choose a password, which works once and for three days. Sign-in is limited to 10 attempts a minute for an address, and a wrong password and an unknown address get the same answer. Sessions, links and access tokens are random and stored only as SHA-256 hashes. A user can access only projects they own, and other projects are reported as not found. Deciding or executing GitHub actions is limited to the operator because they use the saved GitHub token. Creating, changing and deciding resources is recorded in `GET /audit-log`. `DELETE /users/{id}` ends all sessions and tokens of a person immediately. Changing a password ends the other sessions.

Keys for AI, GitHub and Qdrant are entered in the dashboard by the operator and stored encrypted (Fernet). The key that opens them, `SESSION_STATE_ENCRYPTION_KEY`, is in the server's environment and not in the database. No request returns a saved key; the dashboard shows its last four characters. Who can read both the environment and the database can read the keys.

The dashboard holds a session only in an encrypted, `HttpOnly`, `SameSite=Strict` cookie, for 7 days, and refuses API calls from other origins. Set `WEB_SESSION_SECRET` in its environment to keep people signed in across restarts.

The command line, the MCP server and CI use an access token that each person makes under Settings. It can do what the person can do, except for changing accounts and keys. Authenticated requests are limited for each caller, 300 a minute by default, counted separately in each API process; requests without a valid token are not limited. There is no SSO, second factor, TLS termination, or secret manager. Users share one worker, one browser image, one origin allowlist, and one model budget configuration, so this separates cooperating users; it is not isolation between hostile tenants. Compose development database credentials are intentionally local-only.

For a security issue, report privately to the repository owner through their established security channel. Do not include credentials, personal data, or exploit details in a public issue.
