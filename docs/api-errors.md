# API errors

Every route answers errors with the same body:

```json
{"error": {"code": "not_found", "message": "The requested item was not found."}}
```

`code` is stable and meant for the frontend; `message` is short, safe to show, and never contains an API key, a password or the raw input.

## Mapping

| Cause | HTTP | Code |
|---|---|---|
| Not logged in, or the login is invalid, expired or revoked | 401 | `not_authenticated` |
| Wrong username or password | 401 | `invalid_credentials` |
| Missing or wrong invite code at signup (only when one is required) | 403 | `invalid_invite_code` |
| Username taken at signup | 409 | `username_taken` |
| Username or password breaks the account rules | 422 | `invalid_username`, `invalid_password` |
| Row missing or owned by someone else | 404 | `not_found` |
| Invalid request body or parameters | 422 | `validation_error` |
| Invalid API key input | 422 | `invalid_api_key` |
| API key for a provider that takes none (AITY Built-in) | 422 | `unsupported_provider` |
| Stored key can no longer be decrypted | 409 | `stored_key_unreadable` |
| Upload is not multipart | 415 | `unsupported_media_type` |
| Upload is not exactly one file in the `file` field | 400 | `bad_upload` |
| Upload larger than `AITY_MAX_UPLOAD_MB` | 413 | `upload_too_large` |
| Uploaded file cannot become a document | 422 | `unsupported_file_type`, `unreadable_document`, `encrypted_pdf`, `no_text_layer`, `not_utf8`, `empty_document` |
| Cross-site state change | 403 | `origin_check_failed` |
| Provider rejected the key | 400 | `provider_auth` |
| Provider rate limit or no quota left | 429 | `provider_rate_limit` |
| Provider down, overloaded or timed out | 503 | `provider_unavailable` |
| Provider refused our request | 502 | `provider_bad_request` |
| Provider or model not in the catalogue | 422 | `unknown_model` |
| AITY Built-in model other than the active one | 422 | `model_not_active` |
| Cloud provider chosen with no key saved | 422 | `missing_api_key` |
| Comparison or synthesis input that is not `ok` | 422 | `input_not_ok` |
| Two synthesis inputs from one document | 422 | `duplicate_document_input` |
| Identical job already queued or running | 409 | `duplicate_job` |
| Retry of a row a retry cannot fix | 409 | `not_retryable` |
| Two AITY Built-in jobs already queued or running | 429 | `too_many_jobs` |
| Service stopping | 503 | `shutting_down` |
| Job unknown, expired, cancelled or another user's | 404 | `job_not_found` |
| Job lost in a restart | 410 | `job_lost` |
| Cancel of a running or ended job | 409 | `job_running`, `job_finished` |
| Delete of data a queued or running job uses | 409 | `has_queued_jobs` (with `job_ids`), `has_running_job` |
| Delete of an API key a queued or running job needs | 409 | `api_key_in_use` |
| Unknown route, wrong method | 404, 405 | `not_found`, `method_not_allowed` |
| Anything unexpected | 500 | `internal_error` |

- Missing and not-owned rows look the same, so ids of other users cannot be probed.
- Validation messages name the field and the rule, never the value sent.
- A provider error carries its sanitised message (see [provider errors](provider-errors.md)); when the provider said when to retry, the response has a `Retry-After` header.
- An upload rejection carries the extraction step's own message, which says what to fix and never quotes the file.
- A provider's `bad_request` is 502 because the fault is in the request AITY built, not in the user's input.
- For unexpected errors only the exception type is logged by the handler.
- `has_queued_jobs` is the only error with an extra field: `error.job_ids` lists the blocking jobs, so the UI can offer to cancel them.
- A job that ends without a result shows its own `error.code` in the job body, not as an HTTP error (see [jobs](jobs.md)).
- `input_not_ok` and `duplicate_document_input` name the inputs by their labels (A and B, or 1 to n), not by id.

- Both login failures give the same answer, so usernames cannot be probed through login. Signup does say a name is taken.

Routes and dependencies that need another status raise an `ApiError` with a status, code and message; it is answered in the same shape (for example `not_authenticated`, 401, from the login check).
