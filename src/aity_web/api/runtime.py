"""Objects built once at startup: secrets, cipher, database engine and services."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncEngine

from aity_web.api.settings import Settings
from aity_web.db.engine import make_engine, make_session_factory
from aity_web.db.uow import make_uow_factory
from aity_web.llm.registry import build_default_registry
from aity_web.services._common import UowFactory
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.crypto import FernetCipher, load_secrets


@dataclass(frozen=True)
class Runtime:
    """What every request shares; tests build one on the in-memory fakes."""

    jwt_secret: bytes = field(repr=False)
    uow_factory: UowFactory
    auth_service: AuthService
    apikey_service: ApiKeyService
    engine: AsyncEngine | None = None


def build_runtime(settings: Settings) -> Runtime:
    """Load the secrets, model catalogue, engine and services; raise if anything is missing."""
    secrets = load_secrets(settings.master_key_file, settings.jwt_secret_file)
    cipher = FernetCipher(secrets.master_key)
    registry = build_default_registry()  # a broken models.json stops startup too
    engine = make_engine(settings.database_url)  # validates the URL; nothing connects yet
    uow_factory = make_uow_factory(make_session_factory(engine))
    return Runtime(
        jwt_secret=secrets.jwt_secret,
        uow_factory=uow_factory,
        auth_service=AuthService(uow_factory),
        apikey_service=ApiKeyService(uow_factory, cipher, registry=registry),
        engine=engine,
    )


async def close_runtime(runtime: Runtime) -> None:
    """Release the database connections, if the runtime owns an engine."""
    if runtime.engine is not None:
        await runtime.engine.dispose()


__all__ = ["Runtime", "build_runtime", "close_runtime"]
