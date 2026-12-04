"""The login cookie __Host-aity_session: HttpOnly, Secure, SameSite=Lax, Path=/ (ADR-005 §3.4)."""

from __future__ import annotations

from typing import Final

from starlette.responses import Response

from aity_web.api.tokens import TOKEN_TTL

# Chrome and Firefox accept the __Host- prefix on http://localhost (checked 2026-12-03);
# Safari refuses every Secure cookie on plain http, so local development needs another browser.
SESSION_COOKIE: Final = "__Host-aity_session"
SESSION_MAX_AGE: Final = int(TOKEN_TTL.total_seconds())


def set_session_cookie(response: Response, token: str) -> None:
    """Attach the login token; no Domain attribute, as the __Host- prefix requires."""
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_AGE,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    """Delete the login cookie; the attributes must match, or browsers ignore a __Host- deletion."""
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")


def clear_session_cookie_header() -> str:
    """The Set-Cookie value that deletes the login cookie, for error responses."""
    response = Response()
    clear_session_cookie(response)
    return response.headers["set-cookie"]


__all__ = [
    "SESSION_COOKIE",
    "SESSION_MAX_AGE",
    "clear_session_cookie",
    "clear_session_cookie_header",
    "set_session_cookie",
]
