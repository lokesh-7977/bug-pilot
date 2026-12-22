# Dashboard

`apps/web` is a TanStack Start (React 19) application. It replaced the first dashboard, which used Next.js. `REQ.md` names Next.js for the web app; the project owner chose TanStack Start instead on 2026-12-16. The demo target in `apps/demo` is still a Next.js app.

## Run it

```powershell
pnpm --filter @bugpilot/web dev      # development
pnpm --filter @bugpilot/web build    # production build into apps/web/dist
pnpm --filter @bugpilot/web start    # serve that build on http://localhost:3000
```

| Variable             | Meaning                                                                                     |
| -------------------- | ------------------------------------------------------------------------------------------- |
| `BUGPILOT_API_URL`   | Where the dashboard server finds the API. Default `http://127.0.0.1:8000`                   |
| `WEB_SESSION_SECRET` | Encrypts sign-in cookies. Without it a random one is used, and a restart signs everyone out |

Both are read by the dashboard server's own process. It does not read the repository's `.env`.

## How a request travels

```mermaid
flowchart LR
  Page[Page in the browser] -->|/api/*, encrypted cookie| Server[Dashboard server]
  Server -->|Session| API[FastAPI]
  API -->|events, JSON, screenshots| Server --> Page
```

- The browser never holds the session. Signing in with email and password answers with one, which the dashboard server stores in an AES-256-GCM encrypted, `HttpOnly`, `SameSite=Strict` cookie for 7 days. Cookies ignore ports, so on localhost the site under test receives the cookie too. Encryption is what keeps the token from it.
- `/api/*` and server functions refuse requests that come from another origin, including other ports on localhost.
- The production server sends a content security policy with a fresh nonce for every page, plus `nosniff`, `X-Frame-Options: DENY` and a same-origin referrer policy.
- The API remains the only place that decides who may see or do what. The dashboard only hides what would be refused.

## Code layout

| Path             | Contents                                                                                                    |
| ---------------- | ----------------------------------------------------------------------------------------------------------- |
| `src/routes`     | One thin file for each address: URL parameters, data to load, and which feature to show                     |
| `src/features/*` | One folder for each part of the product, with its queries and components                                    |
| `src/shared/ui`  | Buttons, fields, dialogs, tables, tabs, status marks, loading, empty and error states                       |
| `src/shared/api` | Typed API client, event stream reader, and the server side of `/api/*`                                      |
| `src/styles`     | Color, type and spacing tokens for both themes. Components use token names, never raw colors                |
| `generated`      | Types made from the API's OpenAPI description with `pnpm contracts`. A changed API shows up as a type error |

Rules that keep it consistent:

1. **The server's data lives in one cache.** TanStack Query owns it. Components do not copy it into their own state. A change through the API invalidates the matching queries.
2. **The URL holds what a person is looking at.** Tabs, filters, the selected page, test and finding are search parameters, so links, reload and the back button work.
3. **A live run is a list of events.** The event stream appends to the same cache and reconnects after the last event it has. One function turns events into the picture on screen, and another does the same for a finished report, so both look alike. Lists poll every 4 seconds, and only while a run is moving.
4. **Every status has one name, color and icon**, defined in `src/shared/ui/status.tsx`. Color never carries meaning alone.
5. **Each page has loading, empty and error states.** A signed-out answer from the API leads back to sign-in and then to the same page.

## Design

The visual language follows TestSprite's public site in spirit: paper white, near-black ink, a serif for headings, thin borders, small corners, a dotted canvas and a dark sidebar. The name, mark, artwork and text are BugPilot's own.

- Type: Newsreader for headings, Geist for text, Geist Mono for addresses and values. Fonts are served by the dashboard itself.
- Status: green passed, red failed or verified bug, orange blocked or unclear, blue running.
- The landing page shows a real run on a practice shop with planted bugs. A script chose the order of its tests, not an AI model, and the page says so. Its data is in `src/features/landing/example-run.ts`.

## Checked by hand in Chromium on 2026-12-16

Against the Docker backend, with the production build unless noted:

- First setup, sign in, wrong password, sign out, and return to the requested page.
- A live run with steady progress, then pause, resume and stop (development server).
- Findings with evidence, severity review, report downloads, test data, activity.
- Projects: add, rename, delete. Documents and saved logins: add and remove.
- People: add, new password link, remove. A person sees none of the operator's projects, and loses access as soon as they are removed.
- Approvals: reject a draft. Light and dark themes, 1440 and 390 pixels wide, and axe-core rules on every page.

Added and checked the same way until 2026-12-17: saved tests, suites, environments, schedules, notifications, requirements, source code, map, workspaces, evidence, the six kinds of run, Test suites, Integrations and the system state.

The live browser and signing in through it were checked at 1440 pixels. Lists that the browser itself draws, such as an open `<select>`, do not appear in the pictures; the arrow keys still work.

Not checked: creating a GitHub issue, browsers other than Chromium, and a real screen reader. `pnpm --filter @bugpilot/web test` covers logic, not the pages themselves.

## Known gaps

- Generated test data can be viewed and filtered, but not edited or run again, because the API has no endpoint for that.
- The dashboard is not a Docker Compose service. It runs with the commands above.
- Every page shares one JavaScript file of about 190 KB compressed, mostly React and the TanStack libraries.
