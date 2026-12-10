# AITY backend image: the FastAPI app (src/aity_web) with alembic.ini and the migrations.
# Build context: the repository root (`docker compose build backend`). See docs/deployment.md.
FROM python:3.13-slim-trixie
# Python 3.13 minor pinned (docs/python-version.md); patch releases come in on rebuild.

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app

# runtime dependencies only: everything from the "for testing" line on is dropped
COPY src/aity_web/requirements.txt /tmp/requirements.txt
RUN sed '/^# --- for testing ---/,$d' /tmp/requirements.txt > /tmp/runtime.txt \
 && pip install -r /tmp/runtime.txt \
 && rm /tmp/requirements.txt /tmp/runtime.txt

# non-root user; uid 10001 owns the uploads folder on the volume (docs/runbook.md)
RUN groupadd --system --gid 10001 aity \
 && useradd --system --uid 10001 --gid aity --create-home --home-dir /home/aity \
      --shell /usr/sbin/nologin aity

COPY alembic.ini ./
COPY src/aity_web ./src/aity_web

USER 10001:10001
EXPOSE 8000

# One worker: jobs are kept in memory (ADR-006). FORWARDED_ALLOW_IPS (set by compose) names
# the network Caddy is on, so only Caddy's X-Forwarded-* headers are believed. Requests are
# logged by the app's request-ID middleware, not by uvicorn (docs/logging.md).
CMD ["uvicorn", "aity_web.api.app:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--proxy-headers", "--no-access-log"]
