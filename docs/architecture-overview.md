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

## Checking the layers

import-linter enforces the direction `api` → `services` → `repositories` / `llm` → `models`, with `repositories` and `llm` independent of each other. `db` sits beside `repositories` (it implements them) and only `api` builds it at startup. The one allowed exception is `llm.types`, the shared provider names and token usage that `models` and the table definitions use. The desktop app must never be imported.

```
PYTHONPATH=src lint-imports
```

On Windows PowerShell: `$env:PYTHONPATH="src"; lint-imports`.
