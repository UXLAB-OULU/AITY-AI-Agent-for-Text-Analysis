# Database schema

PostgreSQL holds eight tables: `users`, `sessions`, `documents`, `analysis_results`, `user_api_keys`, `comparisons`, `syntheses` and `synthesis_inputs`. The table definitions in `db/tables.py` are the source of truth; migrations are drafted from them. See [database migrations](database-migrations.md).

## Ownership

Data is separated per user in two ways:

- every repository query filters by the user;
- foreign keys are composite, so a document cannot be stored in another user's session, and an analysis cannot point at a document of a different session or user.

## API keys and logout

- `user_api_keys` holds one encrypted key per user and cloud provider (Ollama is not allowed), with a plaintext key hint for the masked list. See [API keys](api-keys.md).
- `users.tokens_valid_after` is empty until the first logout; login tokens issued before it are refused.

## Comparisons and syntheses

- A comparison row names its two input analyses in two columns; the database refuses two equal inputs.
- A synthesis row has its 2-5 inputs in `synthesis_inputs`, one row per input with its position (the label order); an input cannot appear twice in one synthesis.
- Neither keeps a copy of its inputs: the inputs are read from the analysis rows when shown.
- That the inputs belong to the same user and session is checked by the application, not by a foreign key.

## Result rows

Analyses, comparisons and syntheses share the same row rules, enforced by CHECK constraints: the status is `ok`, `partial` or `failed`; failed rows have no payload; non-failed rows have token usage; failed rows, and only those, carry a failure kind (`invalid_json`, `schema_mismatch`, `length` or `other`).

## Deleting

Deleting cascades: a session removes its documents, analyses, comparisons and syntheses; a document removes its analyses; and a user removes everything including stored keys. Deleting an analysis removes the comparisons and syntheses built on it: comparisons by the database, syntheses by the repositories (see [repository contract](repository-contract.md)), because the database alone would only remove the input link and leave a synthesis with fewer inputs. Text files on disk are removed by the service after the commit.

## Word counts

`documents.word_count` and `analysis_results.used_words` (ADR-007) are empty on rows from before W6. When set they are at least 1, and a truncated analysis always records `used_words`. See [input limits and truncation](truncation.md).

## Stored blobs

Payload, token usage and sustainability are stored as JSON and read whole. Changes inside them need no table change, but a new top-level field on a domain model must be mirrored in the table definition by hand.

## Not stored

There is no analysis cache in v1: the cache key is stored on analysis rows but never looked up. Prompt variants stay in code, with no table. Jobs live in memory, with no table.
