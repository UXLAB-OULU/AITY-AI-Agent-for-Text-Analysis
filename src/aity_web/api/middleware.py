"""ASGI middleware: the request ID with one log line per request, and the Origin check
for cross-site POST, PUT, PATCH and DELETE requests (ADR-005 §3.5)."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Iterable

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aity_web.api.errors import error_response
from aity_web.api.settings import normalize_origin
from aity_web.log_context import request_id_var

REQUEST_ID_HEADER = "X-Request-ID"
# a caller's ID is kept only if it is short and plain, so it cannot break a log line
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

access_log = logging.getLogger("aity_web.access")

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


class RequestIdMiddleware:
    """Gives every HTTP request an ID, returns it in X-Request-ID and logs one line per request.

    A valid X-Request-ID from the caller is reused; otherwise a new one is made. The ID stays
    in a context variable while the request runs, so every log line it causes carries it, and
    jobs submitted by the request inherit it. The request line has method, path (no query
    string), status and duration; never headers or bodies.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = incoming_request_id(Headers(scope=scope)) or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            # left set on purpose: the 500 handler outside this middleware logs with the ID
            _log_request(scope, 500, started)
            raise
        _log_request(scope, status, started)
        request_id_var.reset(token)


def incoming_request_id(headers: Headers) -> str | None:
    """The caller's X-Request-ID if it is 1-64 letters, digits, '.', '_' or '-'; else None."""
    value = headers.get(REQUEST_ID_HEADER)
    if value is not None and _VALID_REQUEST_ID.fullmatch(value):
        return value
    return None


def _log_request(scope: Scope, status: int, started: float) -> None:
    """One INFO line per request: method, path, status, milliseconds."""
    elapsed_ms = (time.perf_counter() - started) * 1000
    access_log.info(
        "%s %s status=%d ms=%.0f", scope.get("method", "?"), scope.get("path", "?"), status, elapsed_ms
    )


__all__ = [
    "REQUEST_ID_HEADER",
    "STATE_CHANGING_METHODS",
    "OriginCheckMiddleware",
    "RequestIdMiddleware",
    "incoming_request_id",
]
