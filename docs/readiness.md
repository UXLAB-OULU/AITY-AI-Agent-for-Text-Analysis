# Readiness check

`GET /api/v1/health/ready` tells whether the service can do its work now. It complements `GET /api/v1/health`, which only says the process answers (liveness) and never touches the database.

## What it checks

| Check | Passes when |
|---|---|
| `database` | the database answers a trivial query |
| `ollama` | the Ollama server answers its model list |
| `pinned_model` | the operator's AITY Built-in model is in that list (pulled) |
| `uploads_dir` | the uploads folder exists and a small file can be written to it and removed |

Each check reports `ok`, `fail` or `skipped`:

- If Ollama does not answer, `pinned_model` is `skipped` (it cannot be checked), so only the real cause shows as `fail`.
- If the catalogue offers no AITY Built-in, both Ollama checks are `skipped`.
- A skipped check never makes the service not ready.

The checks run in parallel, each with a 2-second limit, so the answer takes about 2 seconds at most.

## The answer

`200` with `{"status": "ready", "checks": {...}}` when no check failed, otherwise `503` with `"status": "not_ready"`. The body names the checks only; error details go to the server log, by type only.

No login is needed, like the liveness check.

## Who uses it

- The deploy script (W9) waits for `ready` after starting the containers; until then the operator checks it ([runbook](runbook.md)).
- An operator after pulling a new Built-in model: until the model is pulled, the service starts but `pinned_model` fails (ADR-009).

Not checked: the [estimation shim](ollama-shim.md) (the Ollama container's own health check covers it, and without it the estimate degrades instead of failing) and whether the service is shutting down.

Related: [web API](web-api.md).
