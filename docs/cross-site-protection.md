# Cross-site protection

The Vue frontend and the API are served from the same origin (Caddy on Pouta; the Vite dev server proxies `/api` in development). The browser's same-origin rules therefore do most of the work, and there is no CORS by default.

## Origin check

Every POST, PUT, PATCH and DELETE request passes an Origin check before it reaches a route:

- allowed if the browser marks it `Sec-Fetch-Site: same-origin`,
- allowed if its `Origin` header equals the server's own origin, or one listed in `AITY_CORS_ORIGINS`,
- allowed if it has neither header (curl, scripts and tests are not browsers),
- refused with 403 `origin_check_failed` otherwise.

This closes what the `SameSite=Lax` login cookie leaves open: requests from sibling subdomains, and login CSRF (a victim being logged into an attacker's account). GET requests are not checked, which is why no GET route may change state. A test keeps a reviewed list of GET routes and fails when a new one appears; a second test calls every GET route (logged in, anonymous and with a stale cookie, with existing, missing and invalid path values) and fails if any stored data or uploaded file changed or a provider was called.

Behind Caddy, uvicorn runs with `--proxy-headers` and `FORWARDED_ALLOW_IPS` set (by compose) to the network that only Caddy and the backend share, so the server learns its public scheme from Caddy and from no one else. Browsers send `Sec-Fetch-Site` anyway, so same-origin requests pass either way.

## CORS

`AITY_CORS_ORIGINS` is empty by default. It takes a comma-separated list of exact origins (`https://ui.example.org`), never `*` and never a path. When set, those origins may call the API with credentials, and the Origin check trusts them too. It exists only for a future frontend on another origin.

The Content Security Policy and other browser headers are set by Caddy, not by the app (ADR-005 §6.6).
