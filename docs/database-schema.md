# Database schema

PostgreSQL holds five tables: `users`, `sessions`, `documents`, `analysis_results` and `user_api_keys`. The table definitions in `db/tables.py` are the source of truth; migrations are drafted from them. See [database migrations](database-migrations.md).

## Ownership

Data is separated per user in two ways:

- every repository query filters by the user;
- foreign keys are composite, so a document cannot be stored in another user's session, and an analysis cannot point at a document of a different session or user.

## API keys and logout

- `user_api_keys` holds one encrypted key per user and cloud provider (Ollama is not allowed), with a plaintext key hint for the masked list. See [API keys](api-keys.md).
- `users.tokens_valid_after` is empty until the first logout; login tokens issued before it are refused.

## Deleting

Deleting cascades: a session removes its documents and analyses, a document removes its analyses, and a user removes everything including stored keys. Text files on disk are removed by the service after the commit.

## Stored blobs

Payload, token usage and sustainability are stored as JSON and read whole. Changes inside them need no table change, but a new top-level field on a domain model must be mirrored in the table definition by hand.

## Still to come

Comparisons and syntheses (week 8). Prompt variants stay in code, with no table.
