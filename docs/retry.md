# Retrying a failed result

Nothing is retried automatically. When a result failed because the model's output was broken, the user decides whether to spend another call on it, and may retry the same row as often as they like. Decided in ADR-006 (§4.10).

## What can be retried

Only failed rows whose failure kind a stricter instruction can fix:

| Failure kind | Cause |
|---|---|
| `invalid_json` | the output was not valid JSON |
| `schema_mismatch` | valid JSON that does not match the result schema |
| `length` | the output hit the token limit |

Every other failed row has the kind `other` (provider errors, content filter blocks, anything not classified) and `partial` results are never retried: for those the user starts a new request. A retry of any of them answers `409 not_retryable`.

## What a retry sends

The same request as the first run: the row's provider, model and prompt variant, its document or input analyses (read again when the job starts), and the same output-token limit. The only change is one fixed sentence added to the system prompt, once:

> Return only one JSON object that matches the schema, with no text before or after it. Keep every text field short.

The broken output is not sent back. The API key is the one saved when the retry runs, even if the user replaced it since the first run.

## What happens to the row

A retry is a job like any other (see [jobs](jobs.md)): `POST /api/v1/analyses/{id}/retry`, `/comparisons/{id}/retry` or `/syntheses/{id}/retry` answers `202` with the job, and the same submit checks apply (`model_not_active` for a Built-in row made with a model that is no longer active, `missing_api_key`, `duplicate_job` when a retry of the same row is already waiting, `too_many_jobs`).

When the retry ends, the row is overwritten in place, whether the retry succeeded or failed: it keeps its id, session, document or inputs, provider, model and prompt variant, and takes the new status, output, error, failure kind, token usage, sustainability figures and times. Earlier attempts are not kept, so the stored figures show only the last attempt. The row moves to the top of newest-first lists.

While a retry waits or runs, the row, its document or inputs and its session cannot be deleted. If the row is deleted anyway in the moment before the job starts, the job fails with `result_gone`.

Comparisons and syntheses follow the same rules; their sustainability figures are computed again from the inputs.

Related notes: [analysis results](analysis-results.md), [prompt variants](prompt-variants.md), [jobs](jobs.md).
