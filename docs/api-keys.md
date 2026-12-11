# API keys (bring your own key)

Users supply their own keys for Gemini, OpenAI and Anthropic. AITY Built-in needs none and is refused here.

## Storage

- A key is stored encrypted, together with the provider it belongs to. The provider is checked on every read, so a ciphertext copied onto another provider's row is rejected.
- Each key is stored as one Fernet token that encrypts a small JSON payload: the key, its provider, and optionally a base URL and extra settings. Fernet authenticates the token, so a tampered or foreign ciphertext is rejected rather than misread.
- One master key encrypts every user's payload (flat Fernet). It is loaded from a file at startup; see [secrets](secrets.md). Per-user data keys and key rotation are future work.
- The cipher sits behind a small interface, so tests can plug in another one; the service itself never falls back to a fake.
- Keys are validated: printable characters only, no spaces, limited length.
- One row per user and provider. Next to the token sits a plaintext key hint, written in the same save.

## Key hint and mask

- The hint keeps the first 8 and last 4 characters of the key. A key shorter than 24 characters keeps only its last 4, so the hint never shows half of a short key.
- Listing turns the hint into a mask such as `sk-proj-…xyz9` (or `…xyz9` for a short key). This path reads only the hint and never decrypts.
- The hint is the one piece of a key that is readable without the master key; 12 characters of a 40+ character key leave the rest unguessable.

## Handling rules

- Plaintext keys exist only inside the service and in the caller's local variable, which passes them straight to the adapter for one call.
- Keys are never logged, never put in error messages and never returned by the API; listing shows the provider, the mask and when the key was saved.
- If a stored key cannot be decrypted, the user has to enter it again.

## Routes

All under `/api/v1/apikeys`, and only for the logged-in user's own keys.

| Route | Result |
|---|---|
| `POST /apikeys` | stores or replaces the key for `provider`; answers with the mask, never the key |
| `GET /apikeys` | the stored keys as masks, ordered by provider |
| `GET /apikeys/{provider}` | one mask, or 404 |
| `DELETE /apikeys/{provider}` | 204, or 404; 409 `api_key_in_use` while a job of that provider is queued or running |
| `POST /apikeys/{provider}/check` | asks the provider whether the key works |

- Saving makes no provider call. A key is checked only when the user asks.
- The check decrypts the key and lists the provider's models (one page, 15 s timeout, no retries), which every provider allows with any valid key and does not bill. A refused key gives 400 `provider_auth`; other failures map as in [API errors](api-errors.md).
- `ollama` and unknown providers are refused with 422 `unsupported_provider`. A base URL or other extra settings are not accepted by the API in v1.
