"""Login tokens: HS256 JWTs with sub, iat, exp and iss (ADR-005 §3.4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Final
from uuid import UUID

import jwt

ALGORITHM: Final = "HS256"
ISSUER: Final = "aity"
TOKEN_TTL: Final = timedelta(days=7)
LEEWAY: Final = timedelta(seconds=30)
REQUIRED_CLAIMS: Final = ("sub", "iat", "exp", "iss")


class TokenError(Exception):
    """The token is missing, malformed, forged, expired or from another issuer."""


@dataclass(frozen=True)
class TokenClaims:
    """The checked claims of a login token."""

    user_id: UUID
    issued_at: datetime
    expires_at: datetime


def create_token(user_id: UUID, secret: bytes, *, now: datetime | None = None) -> str:
    """Sign a token for the user, valid for TOKEN_TTL from now (absolute, no refresh)."""
    # iat keeps its fraction (RFC 7519 NumericDate allows it), so a logout in the same
    # second still revokes every token issued before it
    issued = (now or datetime.now(timezone.utc)).timestamp()
    claims = {
        "sub": str(user_id),
        "iat": issued,
        "exp": issued + TOKEN_TTL.total_seconds(),
        "iss": ISSUER,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_token(token: str, secret: bytes) -> TokenClaims:
    """Verify signature, algorithm, issuer and times (with LEEWAY); TokenError on any failure."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],  # pinned: never trust the header's alg
            issuer=ISSUER,
            leeway=LEEWAY,
            options={"require": list(REQUIRED_CLAIMS)},
        )
        user_id = UUID(claims["sub"])
        issued_at = datetime.fromtimestamp(claims["iat"], timezone.utc)
        expires_at = datetime.fromtimestamp(claims["exp"], timezone.utc)
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError) as exc:
        raise TokenError(type(exc).__name__) from None
    return TokenClaims(user_id=user_id, issued_at=issued_at, expires_at=expires_at)


__all__ = [
    "ALGORITHM",
    "ISSUER",
    "LEEWAY",
    "REQUIRED_CLAIMS",
    "TOKEN_TTL",
    "TokenClaims",
    "TokenError",
    "create_token",
    "decode_token",
]
