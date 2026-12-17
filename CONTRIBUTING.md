# Development

Read `REQ.md`, `README.md`, `docs/PROGRESS.md`, and `SECURITY.md` before changes. Use pnpm for JavaScript and uv for Python. Keep internal packages private and generated OpenAPI types synchronized.

Run `pnpm lint`, `pnpm typecheck`, `pnpm build`, and `uv run pytest`. Browser tests use real Chromium with an explicitly identified fixture planner; never describe them as model autonomy measurements. Add security, budget, and false-positive coverage when changing execution behavior. No public deployment or paid provider invocation is part of routine checks.
