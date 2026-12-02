"""API settings read from the environment once, when the app is created."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from aity_web.db.engine import DATABASE_URL_ENV
from aity_web.services.crypto import JWT_SECRET_FILE_ENV, MASTER_KEY_FILE_ENV

CORS_ORIGINS_ENV = "AITY_CORS_ORIGINS"
API_DOCS_ENV = "AITY_API_DOCS"

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"", "0", "false", "no", "off"})
_DEFAULT_PORTS = {"http": 80, "https": 443}


class SettingsError(ValueError):
    """An environment setting has a value the API cannot use."""


@dataclass(frozen=True)
class Settings:
    """Startup configuration; None paths and URL fall back to the loaders' defaults."""

    master_key_file: Path | None = None
    jwt_secret_file: Path | None = None
    database_url: str | None = None
    cors_origins: tuple[str, ...] = ()
    docs_enabled: bool = False

    def __post_init__(self) -> None:
        """Normalise and check the CORS origins."""
        object.__setattr__(
            self, "cors_origins", tuple(parse_origin_setting(o) for o in self.cors_origins)
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        """Build the settings from environment variables (os.environ by default)."""
        env = os.environ if environ is None else environ
        return cls(
            master_key_file=_optional_path(env.get(MASTER_KEY_FILE_ENV)),
            jwt_secret_file=_optional_path(env.get(JWT_SECRET_FILE_ENV)),
            database_url=(env.get(DATABASE_URL_ENV) or "").strip() or None,
            cors_origins=tuple(
                part.strip() for part in env.get(CORS_ORIGINS_ENV, "").split(",") if part.strip()
            ),
            docs_enabled=_parse_bool(API_DOCS_ENV, env.get(API_DOCS_ENV, "")),
        )


def normalize_origin(value: str) -> str | None:
    """Return scheme://host[:port] in canonical form, or None if value is not an http(s) origin."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.path or parts.query or parts.fragment:
        return None
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def parse_origin_setting(value: str) -> str:
    """Check one AITY_CORS_ORIGINS entry: an exact origin, never '*'."""
    origin = normalize_origin(value)
    if origin is None:
        raise SettingsError(
            f"{CORS_ORIGINS_ENV}: {value!r} is not an exact origin like https://aity.example.org "
            "(no '*', no path, no trailing slash)"
        )
    return origin


def _optional_path(value: str | None) -> Path | None:
    """Turn an empty or missing value into None."""
    value = (value or "").strip()
    return Path(value) if value else None


def _parse_bool(name: str, value: str) -> bool:
    """Parse a yes/no setting; anything unclear is an error, not a silent False."""
    text = value.strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise SettingsError(f"{name} must be one of 1/0, true/false, yes/no, on/off; got {value!r}")


__all__ = [
    "API_DOCS_ENV",
    "CORS_ORIGINS_ENV",
    "Settings",
    "SettingsError",
    "normalize_origin",
    "parse_origin_setting",
]
