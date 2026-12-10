"""App factory: settings, startup runtime, middleware, error handlers and the /api/v1 router."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from aity_web.api.errors import install_exception_handlers
from aity_web.api.middleware import (
    STATE_CHANGING_METHODS,
    OriginCheckMiddleware,
    RequestIdMiddleware,
)
from aity_web.api.routes import api_router
from aity_web.api.runtime import Runtime, build_runtime, close_runtime
from aity_web.api.settings import Settings
from aity_web.log_context import configure_logging
from aity_web.services.sustainability import init_ecologits

DOCS_URL = "/api/docs"
OPENAPI_URL = "/api/openapi.json"


def create_app(settings: Settings | None = None, *, runtime: Runtime | None = None) -> FastAPI:
    """Build the app; without a runtime, secrets, engine and services load at startup."""
    settings = settings if settings is not None else Settings.from_env()

    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        """Set up logging, build the runtime (fail fast), start the job runner; on shutdown stop
        the runner, then the engine."""
        if runtime is not None:  # injected (tests): the caller owns it and the logging
            yield
            return
        configure_logging(settings.log_level)
        built = build_runtime(settings)
        app.state.runtime = built
        init_ecologits()
        await built.job_runner.start()
        try:
            yield
        finally:
            await built.job_runner.shutdown()  # before the engine goes: running jobs can still write
            app.state.runtime = None
            await close_runtime(built)

    app = FastAPI(
        title="AITY API",
        version="1",
        lifespan=lifespan,
        docs_url=DOCS_URL if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url=OPENAPI_URL if settings.docs_enabled else None,
    )
    app.state.settings = settings
    app.state.runtime = runtime

    install_exception_handlers(app)
    # added first = inner; CORS (if any) wraps the Origin check so its 403 carries CORS headers
    app.add_middleware(OriginCheckMiddleware, trusted_origins=settings.cors_origins)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_credentials=True,
            allow_methods=["GET", *sorted(STATE_CHANGING_METHODS)],
            allow_headers=["Content-Type"],
        )
    app.add_middleware(RequestIdMiddleware)  # outermost: every answer gets an ID and a log line
    app.include_router(api_router)
    return app


__all__ = ["DOCS_URL", "OPENAPI_URL", "create_app"]
