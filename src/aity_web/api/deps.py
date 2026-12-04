"""FastAPI dependencies: the startup runtime, its services and the logged-in user."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from aity_web.api.cookies import SESSION_COOKIE, clear_session_cookie_header
from aity_web.api.errors import ApiError
from aity_web.api.runtime import Runtime
from aity_web.api.tokens import TokenError, decode_token
from aity_web.models import User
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


async def user_from_token(runtime: Runtime, token: str) -> User | None:
    """Return the token's user; None if the token is invalid, expired or revoked, or the user is gone."""
    try:
        claims = decode_token(token, runtime.jwt_secret)
    except TokenError:
        return None
    return await runtime.auth_service.user_for_token(
        user_id=claims.user_id, issued_at=claims.issued_at
    )


async def get_current_user(request: Request) -> User:
    """Return the logged-in user from the session cookie, or answer 401 not_authenticated."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _not_authenticated(clear_cookie=False)
    user = await user_from_token(get_runtime(request), token)
    if user is None:  # a stale cookie: tell the browser to drop it (JavaScript cannot)
        raise _not_authenticated(clear_cookie=True)
    return user


def _not_authenticated(*, clear_cookie: bool) -> ApiError:
    """The 401 answer for a missing, invalid, expired or revoked login."""
    headers = {"Set-Cookie": clear_session_cookie_header()} if clear_cookie else None
    return ApiError(401, "not_authenticated", "Log in to continue.", headers=headers)


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ApiKeyServiceDep = Annotated[ApiKeyService, Depends(get_apikey_service)]
CurrentUser = Annotated[User, Depends(get_current_user)]

__all__ = [
    "ApiKeyServiceDep",
    "AuthServiceDep",
    "CurrentUser",
    "RuntimeDep",
    "get_apikey_service",
    "get_auth_service",
    "get_current_user",
    "get_runtime",
    "user_from_token",
]
