"""FastAPI dependencies that hand the startup runtime and its services to routes."""

from __future__ import annotations

from fastapi import Request

from aity_web.api.runtime import Runtime
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService


def get_runtime(request: Request) -> Runtime:
    """Return the runtime built at startup; raise if the app was not started."""
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is None:
        raise RuntimeError("the API runtime is not available: the app has not started")
    return runtime


def get_auth_service(request: Request) -> AuthService:
    """Return the shared AuthService."""
    return get_runtime(request).auth_service


def get_apikey_service(request: Request) -> ApiKeyService:
    """Return the shared ApiKeyService."""
    return get_runtime(request).apikey_service


__all__ = ["get_apikey_service", "get_auth_service", "get_runtime"]
