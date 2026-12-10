# Logging and request IDs

The backend writes plain text lines with `key=value` pairs to stderr; `docker compose logs backend` shows them. No log files, no structured-logging library.

```
ts=2026-12-11T09:14:03.512Z level=INFO logger=aity_web.access request_id=3f9c… msg="POST /api/v1/sessions/…/analyses status=202 ms=41"
ts=2026-12-11T09:14:03.530Z level=INFO logger=aity_web.services.jobs request_id=3f9c… job_id=0193… msg="job 0193… queued (analysis, ollama/qwen3.5:4b)"
```

## Setup

- Logging is configured once when the app starts (not when a test injects its own runtime). Level from `AITY_LOG_LEVEL`: DEBUG, INFO (default), WARNING, ERROR or CRITICAL.
- uvicorn's own lines go through the same format. uvicorn's access log is off: the app logs requests itself (below).
- `httpx` and `httpcore` are kept at WARNING, so provider calls do not add a line with their URL each.
- Times are UTC. The message is quoted, with quotes and line breaks escaped, so one record is one line; only a traceback follows on extra lines.

## Request IDs

- Every request gets an ID. A caller's `X-Request-ID` is reused if it is 1–64 letters, digits, `.`, `_` or `-`; otherwise a new one is made. It is returned in the `X-Request-ID` response header, also on errors such as a refused Origin check.
- While the request runs, every log line it causes carries `request_id=`.
- One line per request: method, path (without the query string), status and milliseconds.
- An unexpected error is logged with the request's ID before the 500 answer goes out.

## Job IDs

A background job's log lines carry `job_id=`. A job also keeps the `request_id` of the request that submitted it, so a run can be followed from the submit to its end. See [background jobs](jobs.md).

## What is never logged

Request and response bodies, headers, cookies, tokens, passwords, API keys and the invite code. Errors are logged by exception type where the message could hold user data (see the modules' own rules, for example [authentication](authentication.md) and [provider errors](provider-errors.md)).
