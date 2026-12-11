# Job polling in the browser

Every action (analysis, comparison, synthesis, retry) answers `202 Accepted` with a job (see [jobs](jobs.md)). The browser then polls the job until it ends. One composable, `useJobPolling`, does this for all three actions; the workspace store owns one instance.

## Flow

1. A submit returns a job, which is tracked at once. Opening a session also tracks its queued and running jobs from `GET /sessions/{id}/jobs`, so a page reload keeps showing them.
2. Every 2 seconds, while any job is tracked, each one is read with `GET /jobs/{id}`.
3. When a job ends it leaves the list and goes to exactly one handler:

| Answer | Meaning | What the workspace does |
|---|---|---|
| status `finished` | a result row was stored (ok, partial or failed) | reads that one row and puts it in the list |
| status `failed` | the job ended without a row (for example the document was deleted) | shows the job's message, re-reads the results |
| 410 `job_lost` / 404 `job_not_found` | the server restarted or forgot the job | re-reads the results, then offers **Run again** |

A network error or a 5xx keeps the job and tries again on the next tick. A 401 stops polling (the login page takes over).

A queued job can be cancelled (`DELETE /jobs/{id}`); it leaves the list at once. Polling stops when the user leaves the session or logs out.

## Why re-read before a re-run

A job can still finish during the server's shutdown wait, so after a 410 the result may already be stored. Reading the results first lets the user see it before running the same work again.

## Queue text

The API gives a queued job its position among queued Built-in jobs (1 = next); it has no time estimate, so the UI shows only "Next in line" or "N jobs ahead of you".
