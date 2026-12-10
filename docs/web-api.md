# Web API

The FastAPI app lives in `src/aity_web/api/`. Routes are thin: they check the request, call a service, and shape the response.

## Startup

`create_app()` builds the app from settings read once from the environment. Before the first request, startup loads:

- the master key and the JWT secret (see [secrets](secrets.md)),
- the database engine (nothing connects yet; the first request does),
- the model catalogue and the provider registry (used to list providers, check API keys and run analyses),
- the upload folder, created if missing,
- the job runner (see [jobs](jobs.md)) and EcoLogits,
- the shared services (accounts, API keys, sessions, documents, analyses, comparisons, syntheses),
- the readiness checks (see [readiness](readiness.md)).

Startup stops the process if a secret is missing or malformed, the model catalogue is invalid, the upload folder is not set or cannot be created, or the database URL is unusable. There is no fallback. On shutdown the job runner stops first (queued jobs dropped, running ones given up to 45 seconds), then the database connections are released. Run one uvicorn worker: jobs live in the process.

Tests pass a ready-made runtime built on the in-memory fakes instead, so they need no files and no database.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `AITY_MASTER_KEY_FILE` | `/run/secrets/master.key` | master key file |
| `AITY_JWT_SECRET_FILE` | `/run/secrets/jwt_secret` | JWT secret file |
| `AITY_DATABASE_URL` | none (required) | PostgreSQL URL |
| `AITY_UPLOADS_DIR` | none (required) | folder for the text of uploaded documents (see [upload storage](upload-storage.md)) |
| `AITY_MAX_UPLOAD_MB` | 20 | largest file accepted by an upload, 1 to 200 MB (see [document upload](document-upload.md)) |
| `AITY_CORS_ORIGINS` | empty | extra exact origins allowed to call the API (see [cross-site protection](cross-site-protection.md)) |
| `AITY_API_DOCS` | off | turns on Swagger UI at `/api/docs` and the schema at `/api/openapi.json`; keep it off in production |
| `AITY_INVITE_CODE_FILE` | none (open registration) | sign-up invite code file (see [accounts](authentication.md)) |
| `AITY_LOG_LEVEL` | INFO | log level (see [logging](logging.md)) |

## Routes

Every route is under `/api/v1`:

- `GET /api/v1/health`, a liveness check that does not touch the database, and `GET /api/v1/health/ready`, the readiness check (see [readiness](readiness.md));
- `/api/v1/auth/*`, signup, login, the current user and logout (see [login sessions](login-sessions.md));
- `/api/v1/apikeys/*`, the user's own provider keys (see [API keys](api-keys.md));
- `GET /api/v1/providers`, the providers and models a user may pick (see [model catalogue](model-catalog.md));
- `/api/v1/sessions` and `/api/v1/sessions/{id}`, create, list, read, update and delete sessions (see [sessions](sessions.md));
- `POST` and `GET /api/v1/sessions/{id}/documents`, `GET` and `DELETE /api/v1/documents/{id}`, upload, list, read and delete documents (see [document upload](document-upload.md));
- `POST /api/v1/sessions/{id}/analyses`, start an analysis as a job; `POST /api/v1/analyses/{id}/retry`, retry a failed one (see [jobs](jobs.md), [retry](retry.md));
- `GET /api/v1/sessions/{id}/analyses`, `GET /api/v1/documents/{id}/analyses`, `GET` and `DELETE /api/v1/analyses/{id}`, read, list and delete stored analyses (see [analysis results](analysis-results.md));
- `/api/v1/sessions/{id}/comparisons` and `/api/v1/comparisons/{id}` (with `/retry`), start, list, read, retry and delete comparisons (see [comparison](comparison.md));
- `/api/v1/sessions/{id}/syntheses` and `/api/v1/syntheses/{id}` (with `/retry`), the same for syntheses (see [synthesis](synthesis.md));
- `GET` and `DELETE /api/v1/jobs/{id}`, `GET /api/v1/sessions/{id}/jobs`, poll, cancel and list jobs (see [jobs](jobs.md));
- `GET /api/v1/sessions/{id}/export?format=csv`, download the session as a zip of CSV files (see [export](export.md)).

Collections hang under the session they belong to; a single row is addressed by its own id.

Everything except the two health checks and signup/login needs the login cookie.

Every GET route must be read-only; two tests enforce it (see [cross-site protection](cross-site-protection.md)).

All errors use one shape; see [API errors](api-errors.md).

## Running locally

```
pip install -r src/aity_web/requirements.txt
uvicorn aity_web.api.app:create_app --factory --app-dir src --env-file .env --reload
```

Generate the secrets first (`python scripts/generate_dev_secrets.py`) and start the development database (see [development database](development-database.md)).
