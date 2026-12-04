# Web API

The FastAPI app lives in `src/aity_web/api/`. Routes are thin: they check the request, call a service, and shape the response.

## Startup

`create_app()` builds the app from settings read once from the environment. Before the first request, startup loads:

- the master key and the JWT secret (see [secrets](secrets.md)),
- the database engine (nothing connects yet; the first request does),
- the model catalogue and the provider registry (used to check API keys),
- the shared services (accounts, API keys).

Startup stops the process if a secret is missing or malformed, the model catalogue is invalid, or the database URL is unusable. There is no fallback. On shutdown the database connections are released.

Tests pass a ready-made runtime built on the in-memory fakes instead, so they need no files and no database.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `AITY_MASTER_KEY_FILE` | `/run/secrets/master.key` | master key file |
| `AITY_JWT_SECRET_FILE` | `/run/secrets/jwt_secret` | JWT secret file |
| `AITY_DATABASE_URL` | none (required) | PostgreSQL URL |
| `AITY_CORS_ORIGINS` | empty | extra exact origins allowed to call the API (see [cross-site protection](cross-site-protection.md)) |
| `AITY_API_DOCS` | off | turns on Swagger UI at `/api/docs` and the schema at `/api/openapi.json`; keep it off in production |

## Routes

Every route is under `/api/v1`:

- `GET /api/v1/health`, a liveness check that does not touch the database;
- `/api/v1/auth/*`, signup, login, the current user and logout (see [login sessions](login-sessions.md));
- `/api/v1/apikeys/*`, the user's own provider keys (see [API keys](api-keys.md)).

Everything except health and signup/login needs the login cookie. Sessions, documents and analyses follow in W5, all behind the same login check.

Every GET route must be read-only; two tests enforce it (see [cross-site protection](cross-site-protection.md)).

All errors use one shape; see [API errors](api-errors.md).

## Running locally

```
pip install -r src/aity_web/requirements.txt
uvicorn aity_web.api.app:create_app --factory --app-dir src --env-file .env --reload
```

Generate the secrets first (`python scripts/generate_dev_secrets.py`) and start the development database (see [development database](development-database.md)).
