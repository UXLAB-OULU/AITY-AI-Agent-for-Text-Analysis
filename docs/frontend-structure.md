# Frontend structure

The web frontend lives in the top-level `frontend/` folder: Vue 3 with TypeScript, built by Vite, state in Pinia, routing with Vue Router, components from PrimeVue (Aura preset, light only) with PrimeIcons, and the Inter font served from the app itself.

## Layers

One rule keeps the code easy to follow: **components never call the API.**

| Folder | Holds | May call the API |
|---|---|---|
| `src/api/` | `client.ts` (the one fetch wrapper and the error shape), `endpoints.ts` (one function per route), `types.ts` (response shapes, mirroring `models/api.py`) | it is the API |
| `src/stores/` | Pinia stores: the logged-in user, the sessions list, the model catalogue, API keys, and the open session (`workspace`) | yes |
| `src/composables/` | reusable logic: job polling, titles for results, the workspace context | yes (polling) |
| `src/lib/` | plain functions and constants: formatting, selection rules, delete cascade, messages, values copied from the server | no |
| `src/components/`, `src/pages/` | presentation only | no |

The API client:

- sends every request to the same origin (`/api/v1/...`), so the HttpOnly login cookie goes with it; the app never reads or stores a token;
- turns every non-2xx answer into an `ApiError` with the API's `code` and `message` (and `job_ids` when a delete is blocked);
- on a 401 sends the user to the login page, except for `/auth/me` and login, which handle it themselves;
- uploads with `XMLHttpRequest`, because `fetch` reports no upload progress.

On page load the router asks `GET /auth/me` once: a valid cookie opens the app, a 401 shows the login page.

## Values copied from the server

Some values are shown before the server is asked and the API does not expose them. They live in `src/lib/constants.ts` and are **updated by hand**:

- the latency hint per model, copied from `models.json` `latency_hint` (a model missing from the map shows no hint);
- the upload limit text (20 MB, `AITY_MAX_UPLOAD_MB`);
- the Built-in per-user job cap used in the 429 message.

The server stays the real guard: it still answers 413, 422 or 429.

## Running it

Node.js 20.19 or newer and npm 11 or newer. Both are enforced: `package.json` lists them under `engines` and `frontend/.npmrc` sets `engine-strict=true`, so an older npm refuses to install. (npm 10 also fails to resolve the Vitest dependency tree from scratch.)

```
cd frontend
npm ci                  # clean install, exactly what the lockfile says
npm install <package>   # add or upgrade a package; updates the lockfile
```

Use `npm ci` for a fresh checkout and in builds: it installs exactly the lockfile and stops if `package.json` and the lockfile disagree. `npm install` may rewrite the lockfile, so use it only when changing dependencies, and commit the lockfile with the change.

Start the API (see [web API](web-api.md)) on port 8000, then:

```
npm run dev        # http://localhost:5173, /api/ is proxied to http://127.0.0.1:8000
npm run build      # type-check and build into dist/
npm run preview    # serve dist/ on http://localhost:4173 with the Report-Only CSP
npm test           # Vitest unit tests
npm run lint       # ESLint (vue/no-v-html is an error)
npm run format     # Prettier
```

`AITY_API_URL` points the proxy at another API address. The proxy matches `/api/` with the slash, so the `/api-keys` page is not sent to the API. Browser and API share one origin in development too, so the cookie and the Origin check work as in production. Use Chrome or Firefox: they accept the `__Host-` cookie on `http://localhost`, Safari does not.

## Tests

Unit tests sit next to the code (`*.test.ts`) and cover the API client, job polling, the selection rules, the delete cascade, formatting and the copied values. Test-only row builders are in `src/test/factories.ts`. The screens were checked end to end in a browser against the API with scripted language models (see [frontend spikes](frontend-spikes.md)).
