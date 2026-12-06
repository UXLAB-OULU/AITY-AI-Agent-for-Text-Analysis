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
| Unknown route, wrong method | 404, 405 | `not_found`, `method_not_allowed` |
| Anything unexpected | 500 | `internal_error` |

- Missing and not-owned rows look the same, so ids of other users cannot be probed.
- Validation messages name the field and the rule, never the value sent.
- A provider error carries its sanitised message (see [provider errors](provider-errors.md)); when the provider said when to retry, the response has a `Retry-After` header.
- An upload rejection carries the extraction step's own message, which says what to fix and never quotes the file.
- A provider's `bad_request` is 502 because the fault is in the request AITY built, not in the user's input.
- For unexpected errors only the exception type is logged by the handler.

- Both login failures give the same answer, so usernames cannot be probed through login. Signup does say a name is taken.

Routes and dependencies that need another status raise an `ApiError` with a status, code and message; it is answered in the same shape (for example `not_authenticated`, 401, from the login check).
