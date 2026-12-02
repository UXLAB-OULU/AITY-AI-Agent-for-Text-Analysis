"""Origin check: refuses cross-site POST, PUT, PATCH and DELETE requests (ADR-005 §3.5)."""

from __future__ import annotations

from collections.abc import Iterable

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from aity_web.api.errors import error_response
from aity_web.api.settings import normalize_origin

STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginCheckMiddleware:
    """Pure ASGI middleware; safe methods and non-HTTP scopes pass through untouched."""

    def __init__(self, app: ASGIApp, *, trusted_origins: Iterable[str] = ()) -> None:
        """Wrap app; trusted_origins are extra exact origins (the CORS list), already normalised."""
        self.app = app
        self.trusted_origins = frozenset(trusted_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in STATE_CHANGING_METHODS:
            if not self.is_allowed(scope):
                response = error_response(
                    403, "origin_check_failed", "Cross-site requests are not allowed."
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def is_allowed(self, scope: Scope) -> bool:
        """Allow same-origin browsers, our own or a trusted Origin, and clients sending neither header."""
        headers = Headers(scope=scope)
        fetch_site = headers.get("sec-fetch-site")
        origin = headers.get("origin")
        if fetch_site is None and origin is None:
            return True  # not a browser (curl, scripts, tests)
        if fetch_site == "same-origin":
            return True
        if origin is None:
            return False
        normalized = normalize_origin(origin)  # "null" and junk become None
        if normalized is None:
            return False
        return normalized == _own_origin(scope, headers) or normalized in self.trusted_origins


def _own_origin(scope: Scope, headers: Headers) -> str | None:
    """This server's origin from the request's scheme and Host header."""
    host = headers.get("host")
    if not host:
        return None
    return normalize_origin(f"{scope.get('scheme', 'http')}://{host}")


__all__ = ["STATE_CHANGING_METHODS", "OriginCheckMiddleware"]
