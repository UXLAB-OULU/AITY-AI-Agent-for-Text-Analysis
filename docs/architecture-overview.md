# Architecture overview

The web service lives in `src/aity_web` and is built in layers. Each layer only talks to the one below it.

| Layer | Purpose | Notes |
|---|---|---|
| `api` | FastAPI app: settings, startup, routes, error shape, Origin check | [web API](web-api.md) |
| `services` | Business logic: sessions, documents, analyses, comparisons, syntheses, jobs, API keys, sustainability | [analysis flow](analysis-flow.md) |
| `repositories` | Interfaces for reading and writing stored data, plus in-memory fakes for tests | [repository contract](repository-contract.md) |
| `db` | PostgreSQL engine, table definitions, unit of work, migrations | [database schema](database-schema.md) |
| `llm` | Provider-independent access to language models | [provider adapters](llm-provider-adapters.md) |
| `models` | Shared data shapes (users, sessions, documents, results) | [domain models](domain-models.md) |

Two ideas shape the design:

- Services never talk to SQL or to a model SDK directly. They use repository interfaces and the provider registry, so storage and providers can be swapped or faked in tests.
- The desktop app (`aity_desktop`) is separate and is never imported by the web service.

## Frontend and serving

The Vue 3 frontend in `frontend/` talks to the service only through the web API, on the same origin (`/api/v1/...`), so the login cookie goes with every request and no CORS is needed. See [frontend structure](frontend-structure.md).

In production the service runs as four containers:

| Container | Runs |
|---|---|
| `web` | Caddy with the built frontend inside: serves the app's files, forwards `/api/` to `backend`, handles HTTPS (Let's Encrypt certificates) and sets the browser security headers |
| `backend` | the FastAPI app (one uvicorn worker, because jobs are kept in memory) |
| `ollama` | AITY Built-in with the estimation shim; reachable only on the internal network |
| `postgres` | the database |

The database, the uploaded text, the Ollama models and Caddy's certificates live on one attached volume on Pouta; the secrets stay on the VM's own disk. See [upload storage](upload-storage.md) and [secrets](secrets.md).

The frontend is built into the `web` image, so it has no container of its own: after the build it is only static files. See [cross-site protection](cross-site-protection.md) and [browser-side rules](browser-side-rules.md).

## Checking the layers

import-linter enforces the direction `api` → `services` → `repositories` / `llm` → `models`, with `repositories` and `llm` independent of each other. `db` sits beside `repositories` (it implements them) and only `api` builds it at startup. The one allowed exception is `llm.types`, the shared provider names and token usage that `models` and the table definitions use. The desktop app must never be imported.

```
PYTHONPATH=src lint-imports
```

On Windows PowerShell: `$env:PYTHONPATH="src"; lint-imports`.
