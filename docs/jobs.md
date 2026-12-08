# Background jobs

Every analysis, comparison and synthesis runs as a background job inside the API process. A request never waits for a language model: the POST checks what the user can fix, answers `202 Accepted` with the job, and the client polls the job until it ends. Decided in ADR-006.

## Life of a job

States: `queued` → `running` → `finished` or `failed`. A job never moves back.

- `queued`: accepted, waiting for its provider's turn.
- `running`: reading the inputs, decrypting the key, calling the model, writing the row.
- `finished`: the run wrote its result row. The row has its own status (`ok`, `partial` or `failed`), which the job shows as `result_status`. A provider error or a broken output is a finished job with a failed result.
- `failed`: the run ended without a row, for example because the document text could no longer be read or an input was deleted just before the job started (`document_gone`, `input_gone`, `session_gone`, `result_gone`). The job carries `error.code` and `error.message`.

A cancelled job is removed, not kept as a state. Jobs that were queued or running when the process stopped are gone; polling one answers `410 job_lost`, and the user starts the action again after checking the results (a Built-in job may have finished during the shutdown wait).

## Submit

Before a job is queued, in this order: the session is the user's, the document (or every input analysis) is the user's and in that session (`404` otherwise, the same answer as for another user's row), for comparisons and syntheses the inputs are `ok` and a synthesis has one per document (`422 input_not_ok`, `422 duplicate_document_input`), provider and model are known and active (`422 unknown_model`, `422 model_not_active`), a key is saved for a cloud provider (`422 missing_api_key`; it is not decrypted yet), no identical job is queued or running (`409 duplicate_job`), the user has fewer than two AITY Built-in jobs (`429 too_many_jobs`), and the service is not stopping (`503 shutting_down`).

Two jobs are identical when they have the same user, kind, provider, model and set of inputs; the order of the inputs does not matter. Finished jobs never block a new run.

When the job starts, it checks again what may have changed since the click: the session, the document or input analyses, a retried row and the saved key. These checks are guards only, because deletes are blocked while a job uses the data (below).

## Turns and the queue

AITY Built-in runs one job at a time, for all users together, in the order the jobs were submitted (an `asyncio.Semaphore(1)`, which serves waiters in order on Python 3.11 and later; see [Python version](python-version.md)). Cloud providers are not limited by AITY; each user's key meets the provider's own rate limits.

A queued job shows its queue position: 1 means next. It counts every user's queued Built-in jobs ahead of it, but shows only the number.

## Cancel and blocked deletes

`DELETE /api/v1/jobs/{id}` cancels a queued job (`204`); a running job cannot be cancelled (`409 job_running`) and an ended one answers `409 job_finished`.

While a job is queued or running, the data it uses cannot be deleted: its session, its document (also the document behind an input analysis), an input analysis, and a row being retried. The answer is `409 has_running_job` if one of those jobs runs, otherwise `409 has_queued_jobs` with the blocking job ids in `error.job_ids`, so the UI can offer to cancel them. The API key of a provider cannot be deleted while the user has a job on that provider (`409 api_key_in_use`); replacing the key is allowed, and a queued job uses the new key.

## Where jobs live

Jobs are kept in memory in the API process (a `JobStore`; a store in the database can replace it later without changing the routes). Results are written to the database only when a run ends. Ended jobs stay visible for one hour; after that the result list is the record.

Job ids are UUIDv7, so the id carries its creation time: an id older than the current process means the job was lost in a restart (`410`), anything else unknown is `404 job_not_found`, including another user's job.

The service therefore runs with one uvicorn worker. On shutdown it stops accepting jobs, drops the queued ones, waits up to 45 seconds for running ones and then cancels them; the database connections close only after that, so a job that ends during the wait still saves its row.

## Routes

| Route | Answer |
|---|---|
| `POST /sessions/{sid}/analyses` with `document_id`, `provider`, `model` | `202` job, `Location: /api/v1/jobs/{id}` |
| `POST /analyses/{aid}/retry` | `202` job (see [retry](retry.md)) |
| `POST /sessions/{sid}/comparisons`, `POST /comparisons/{cid}/retry` | `202` job (see [comparison](comparison.md)) |
| `POST /sessions/{sid}/syntheses`, `POST /syntheses/{yid}/retry` | `202` job (see [synthesis](synthesis.md)) |
| `GET /jobs/{id}` | `200` job; `404 job_not_found`, `410 job_lost` |
| `DELETE /jobs/{id}` | `204`; `409 job_running`, `409 job_finished` |
| `GET /sessions/{sid}/jobs` | the session's jobs still in memory, newest first |

A job shows its kind, session, provider, model, inputs, the row it retries, status, queue position, result id and status, error and timestamps. The result itself is read from its own route, for example `GET /analyses/{id}`.

Related notes: [analysis flow](analysis-flow.md), [comparison](comparison.md), [synthesis](synthesis.md), [retry](retry.md), [API errors](api-errors.md), [web API](web-api.md).
