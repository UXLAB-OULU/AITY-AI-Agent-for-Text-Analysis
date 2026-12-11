# Images and compose stack

Production runs four containers on one CSC Pouta VM, built on the VM from this repository (no registry). `docker-compose.yml` at the repository root describes them. Setting up and operating the VM is in the [runbook](runbook.md).

| Service | Image | Reaches | Published |
|---|---|---|---|
| `web` | `docker/web/Dockerfile`: the Vue build (Node 24) inside Caddy 2.11 | `backend` | 80, 443 (TCP) |
| `backend` | `docker/backend/Dockerfile`: Python 3.13, `src/aity_web`, `alembic.ini` and the migrations | `postgres`, `ollama`, the cloud providers | no |
| `ollama` | `docker/ollama/Dockerfile`: Ollama + the estimation shim | the Ollama registry (model pulls) | no |
| `postgres` | `postgres:16-alpine` | – | no |

## Networks

- `internal`: postgres, ollama, backend.
- `edge`: web and backend only, on a fixed subnet. uvicorn runs with `--proxy-headers` and believes `X-Forwarded-*` only from that subnet (`FORWARDED_ALLOW_IPS`), so the backend learns the public scheme from Caddy and from no one else (see [cross-site protection](cross-site-protection.md)).
- Only `web` publishes ports; Ollama and the database are never reachable from outside.

## Backend image

- One uvicorn worker, because jobs live in the process ([background jobs](jobs.md)); compose gives it 60 s to stop, more than the 45 s the app waits for running jobs.
- Runs as uid 10001, which owns the uploads folder on the volume.
- Installs `src/aity_web/requirements.txt` without its testing section (the last section of the file).
- Migrations are an explicit step, never run at start: `docker compose run --rm backend alembic upgrade head`.

## Web image

- Stage 1 runs `npm ci` and `npm run build` in `frontend/`; stage 2 copies `dist/` and `docker/web/Caddyfile` into the Caddy image. The build checks the Caddyfile (`caddy validate`).
- The site address, ACME directory and HSTS max-age come from the environment, so the same image serves `https://aity.tungo-dev.com` and `http://localhost`.
- Caddy's request body limit is the upload limit (`AITY_MAX_UPLOAD_MB`) plus 5 MiB, so the API's own 413 answers an oversized upload ([document upload](document-upload.md)).
- Routing, caching and the security headers are explained with the rules they implement ([browser-side rules](browser-side-rules.md)).

## Data and secrets

- Data folders on the attached volume (`AITY_DATA_DIR`, default `/media/volume`): `postgres/` (uid 70), `uploads/` (uid 10001), `ollama/`, `caddy/` (certificates and the ACME account).
- Secrets on the VM's own disk in `/opt/aity/secrets/`, mounted read-only under `/run/secrets/`: `master.key`, `jwt_secret`, `invite_code` ([secrets](secrets.md)). The backend reads them as uid 10001, so the files must be readable by that uid.
- The database password is in `.env` next to `docker-compose.yml` (gitignored, mode 0600) as `POSTGRES_PASSWORD`; compose passes it to postgres and builds the backend's database URL from it. It is therefore visible in `docker inspect`, unlike the file secrets; accepted, because anyone who can run `docker` on the VM can read the secret files too (ADR-005 §5).

## Local run

`compose.local.yml` runs the same images on a laptop at `http://localhost`: no certificate, no HSTS, data under `./var/data` (the database in a named volume, because Postgres cannot set permissions on a Windows bind mount) and the development secrets from `var/secrets/`. The commands are at the top of the file. It needs `POSTGRES_PASSWORD` in `.env` (see `.env.example`) and at least 5 CPUs for the Ollama container.

For day-to-day development the separate `compose.dev.yml` (database only) with uvicorn and Vite stays the quicker loop ([development database](development-database.md), [frontend structure](frontend-structure.md)).
