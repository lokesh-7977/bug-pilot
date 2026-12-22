# Deployment

## Local V3 upgrade

Before rebuilding, query run status in PostgreSQL and wait for all active runs to finish. Back up the source and database. For Windows PowerShell, use pg_dump -Fc -f inside the container and docker compose cp to preserve binary bytes. Verify pg_restore -l and compare SHA-256 checksums before migration.

Run docker compose build api followed by docker compose up -d. Verify alembic_version, run and finding counts, and /health. Build apps/web with vite build, restart its production server with the package start command and check that served assets match dist/client. Verify Demo on localhost:3001. Avoid replaying historical settings when testing new features.

The pre-upgrade files are .backup/pre-v3-source.tgz and .backup/bp-before017.dump. Restore into an isolated database for verification. Replacing a live database requires separate approval.

This describes the local Compose stack and what must change before any other deployment. See [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) first: this release is not ready for public or untrusted use.

## Local stack

```powershell
uv run python infrastructure/scripts/configure_local.py   # creates .env only if it is missing
docker compose up -d --build
docker compose ps
curl.exe http://localhost:8000/ready
```

| Service                       | Address               | Purpose                                                                |
| ----------------------------- | --------------------- | ---------------------------------------------------------------------- |
| `api`                         | `127.0.0.1:8000`      | HTTP API                                                               |
| `worker`                      | none                  | Runs the agent and Chromium                                            |
| `dispatcher`                  | none                  | Publishes queued runs, detects lost workers, deletes expired artifacts |
| `migrate`                     | none                  | Applies migrations and exits                                           |
| `demo`                        | internal network only | Synthetic application under test                                       |
| `demo-proxy`                  | `127.0.0.1:3001`      | Lets a browser on this computer open the demo                          |
| `postgres`, `redis`, `qdrant` | `127.0.0.1` only      | Storage, broker, vectors                                               |

Inside Compose the demo is `http://demo:3001`. In a project, `localhost` means the computer that runs Docker, so `http://localhost:3001` reaches the same demo. Docker reaches only apps that listen on `127.0.0.1` or on all addresses; Vite listens on IPv6 alone unless it is started with `--host 127.0.0.1`.

The Python image contains Chromium and the embedding model, so a run needs no downloads. All Python services use one image, `bugpilot-python:local`.

## Configuration

`.env.example` documents every setting. Compose overrides the addresses and paths that differ inside containers.

- `SESSION_STATE_ENCRYPTION_KEY` is required before saving browser sessions. Back it up with the `sessions` volume.
- Keys are not in this file. The operator enters the provider, model, key and price of an AI model in the dashboard under Integrations. The database stores them encrypted with `SESSION_STATE_ENCRYPTION_KEY`, so keep a copy of that one. Ollama needs neither a key nor a rate. Without AI, scans, saved tests and schedules still work.
- A GitHub token and the list of repositories are needed for issues and private source code. They are entered in the same place.
- `ARTIFACT_QUOTA_MB` limits the space for pictures, videos and traces. The oldest runs lose them first. Videos of defects are in the database, so they are part of its backup and make it larger.
- `ARTIFACT_RETENTION_DAYS` is `0` by default, which keeps artifacts. A positive value deletes the files of runs that ended longer ago; database reports are kept.

`ALLOWED_ORIGINS` in `docker-compose.yml` is `*`, so every site may be tested. To limit it, list addresses separated by commas. To test another containerized application, attach it to the `target` network only.

Recreate the containers after changing `.env`: `docker compose up -d`.

## Operations

- **State:** `GET /status` and the Settings page ask the database, queue, workers and browser.
- **Logs:** `docker compose logs -f api worker dispatcher`. The worker and dispatcher write JSON lines with `run_id`; secrets are redacted and page content is not logged.
- **Metrics:** `GET /metrics/summary`. A measurement with no data is `null`.
- **Lost worker:** the lease expires after 30 seconds and the dispatcher marks the run `interrupted`. It is not replayed because the last submission may have succeeded. Check the application, then start a new run.
- **More workers:** `docker compose up -d --scale worker=2`. Each worker may use 2 GB of memory and two CPUs.
- **Deleting data:** `DELETE /projects/{id}` permanently removes a project with its runs, evidence, knowledge and saved sessions. Cancel its active runs first. `DELETE /projects/{id}/knowledge?source=...` removes one knowledge source.
- **Backup of the database:** `docker compose exec -T postgres pg_dump -U bugpilot -Fc bugpilot > bugpilot.dump`. Make one before every update, because migrations run when the stack starts.
- **Backup of files:** back up the `postgres_data`, `artifacts` and `sessions` volumes. `qdrant_storage` can be rebuilt by ingesting the knowledge sources again.
- **Qdrant upgrade:** earlier versions of this stack stored vectors in the `qdrant_data` volume with Qdrant 1.13. Version 1.20 uses a new volume and starts empty, so ingest existing knowledge sources again. The old volume is not deleted.

## Before any shared deployment

1. Terminate TLS in front of the API and keep every other service private.
2. Replace the Compose database password and store secrets in a secret manager.
3. Run workers in a network with an egress allowlist that permits only the model provider and the authorized targets.
4. Use managed PostgreSQL with backups, and shared storage for artifacts and sessions. The code currently writes to a local filesystem only.
5. Put an identity-aware proxy in front that also limits anonymous requests.
6. Verify that people own the sites they add, and run the browser in a container without secrets. Until then, set `ALLOWED_ORIGINS` to a fixed list.
