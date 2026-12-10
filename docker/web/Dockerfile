# AITY web image: the built Vue app served by Caddy, which also forwards /api/* to the
# backend, gets the HTTPS certificate and sets the browser headers (ADR-005 §6.6).
# Build context: the repository root (`docker compose build web`). See docs/deployment.md.

# --- stage 1: build the frontend (Node 24 ships npm 11, which frontend/.npmrc requires) ---
FROM node:24-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- stage 2: Caddy with the built files (2.11 minor pinned; patch releases on rebuild) ---
FROM caddy:2.11-alpine
COPY docker/web/Caddyfile /etc/caddy/Caddyfile
COPY docker/web/entrypoint.sh /usr/local/bin/aity-web-entrypoint
COPY --from=build /app/dist /srv
RUN chmod +x /usr/local/bin/aity-web-entrypoint \
 && AITY_SITE_ADDRESS=http://localhost AITY_REQUEST_BODY_MAX=25MiB \
    caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

ENTRYPOINT ["/usr/local/bin/aity-web-entrypoint"]
