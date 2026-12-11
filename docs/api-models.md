# API models

Request and response bodies for the web API are separate from the stored domain models.

## Endpoints covered

| Action | Request | Response |
|---|---|---|
| Any error | none | the error body (see [API errors](api-errors.md)) |
| Health check | none | `ok` |
| Readiness check | none | `ready` or `not_ready` and `ok` / `fail` / `skipped` per check (see [readiness](readiness.md)) |
| Register, log in | username and password | the user (id, username, created_at) |
| Current user | none | the user |
| Save API key | provider and key | the key's provider, mask and timestamps |
| List API keys | none | provider, mask and timestamps per key |
| Check API key | none | the provider and `valid: true` |
| List providers | none | each provider with its display name, whether it needs an API key, and its models (id, name, tier, default, context window, word cap, character budget, latency hint) |
| Create session | name, optional description | the session with its document count |
| List or read sessions | none | the sessions with their document counts |
| Update session | any of name and description | the session |
| Delete session | none | no content |
| Upload document | multipart file | the document |
| List or read documents | none | the documents, with character and word counts (no word count before W6) |
| Delete document | none | no content |
| Start analysis | document id, provider and model | the job (202) |
| Retry analysis | none | the job (202) |
| Read job | none | the job: kind, session, provider, model, inputs, retried row, status, queue position, result id and status, error, times |
| List a session's jobs | none | the jobs still in memory |
| Cancel job | none | no content |
| List or read analyses | none | the analyses, failed ones included, with the words sent and any truncation warning |
| Delete analysis | none | no content |
| Start comparison or synthesis | two (comparison) or 2-5 (synthesis) distinct analysis ids, provider and model | the job (202) |
| Retry comparison or synthesis | none | the job (202) |
| List or read comparisons and syntheses | none | each row with its inputs read live (label, analysis and document ids, document name, provider, model, summary, keywords, topics, energy, CO2e, estimation source, no-estimate flag), the computed sustainability figures, and for comparisons `same_document` |
| Delete comparison or synthesis | none | no content |

## Principles

- Request bodies refuse unknown fields, so a client cannot sneak in extras such as a prompt variant.
- Responses never include internal fields: user ids, stored text paths and hashes, the cache key and server-side sustainability warnings. Password hashes, login tokens and API keys never appear in any response.
- Account and key bodies only cap their size; the account and key rules are checked by the services, so their messages stay the same everywhere.
- The provider list leaves out the catalogue's internal fields (options, prompt profile, notes, smoke-test dates).
- In a session update, an omitted field stays unchanged, a null or blank description clears it, and the name cannot be null.

See [domain models](domain-models.md).
