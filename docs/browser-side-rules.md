# Browser-side security rules

These rules come from ADR-005 §6.6. Documents are untrusted, and so is everything a language model writes about them.

## No HTML from data

LLM output (summaries, keywords, topics, comparison and synthesis text) and file names are rendered only with Vue's `{{ }}` interpolation, which escapes them. `v-html` is not used anywhere; ESLint's `vue/no-v-html` rule is set to error, so `npm run lint` fails if it appears. If Markdown rendering is ever wanted, the HTML goes through DOMPurify first.

The CSV export applies the same idea to spreadsheets: text cells that would run as a formula are escaped (see [export](export.md)).

## Login cookie

The login token sits in the `__Host-aity_session` cookie: HttpOnly, Secure, SameSite=Lax, Path=/. JavaScript cannot read it and the app never stores a token; it asks `GET /auth/me` who is logged in. The frontend and `/api` share one origin, so there is no CORS. See [login sessions](login-sessions.md) and [cross-site protection](cross-site-protection.md).

API keys are typed into a masked field, sent once, and never read back; the page lists masks only. See [API keys](api-keys.md).

## Content Security Policy

The policy for the app's pages:

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;
font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self';
frame-ancestors 'none'
```

- Scripts only from the app's own files: no inline scripts, no `eval`.
- `style-src` allows inline styles because PrimeVue's styled mode adds its theme as `<style>` tags at run time (measured in W7, see [frontend spikes](frontend-spikes.md)). Only styles are relaxed.
- Fonts are self-hosted (Inter and PrimeIcons come from npm), so `font-src 'self'` is enough.
- `frame-ancestors 'none'` stops other sites from framing the app (clickjacking).
- In production (HTTPS, Caddy) the policy also carries `upgrade-insecure-requests`; the local preview leaves it out because it runs on plain HTTP.

## Other headers

Caddy (`docker/web/Caddyfile`) enforces the policy above and adds:

- `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` and `Permissions-Policy` (no camera, microphone or location) on every answer; the `Server` header is removed.
- `/api/*` answers get the stricter `default-src 'none'; frame-ancestors 'none'`.
- HSTS over HTTPS only, one day at first (`AITY_HSTS_MAX_AGE`), no `preload` (hard to undo once browsers have seen it).

The local compose run on `http://localhost` gets the same headers without HSTS and `upgrade-insecure-requests`. `npm run preview` sends the policy as Report-Only. The Vite dev server sends no CSP: hot reload needs inline code and a websocket.

## Routing and caching

| Path | Answer | Cache |
|---|---|---|
| `/api/*` | forwarded to the backend (`/api-keys` is a page, not part of this) | – |
| `/assets/*` | built files with a hash in the name; a missing one is 404 | one year, immutable |
| anything else | the file if it exists, else `index.html` (the Vue router's pages) | `no-cache` |

`no-cache` on `index.html` means a new deploy is picked up at the next page load, while the hashed files never need rechecking.
