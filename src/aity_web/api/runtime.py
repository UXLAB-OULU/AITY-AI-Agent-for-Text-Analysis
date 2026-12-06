"""Objects built once at startup: secrets, cipher, database engine, storage and services."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncEngine

from aity_web.api.settings import Settings
from aity_web.db.engine import make_engine, make_session_factory
from aity_web.db.uow import make_uow_factory
from aity_web.llm.registry import LLMProviderRegistry, build_default_registry
from aity_web.services._common import UowFactory
from aity_web.services.analysis_service import AnalysisService
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.crypto import FernetCipher, load_secrets
from aity_web.services.document_service import DocumentService
from aity_web.services.session_service import SessionService
from aity_web.services.upload_storage import UploadStorage


@dataclass(frozen=True)
class Runtime:
    """What every request shares; tests build one on the in-memory fakes."""

    jwt_secret: bytes = field(repr=False)
    uow_factory: UowFactory
    registry: LLMProviderRegistry
    storage: UploadStorage
    auth_service: AuthService
    apikey_service: ApiKeyService
    session_service: SessionService
    document_service: DocumentService
    analysis_service: AnalysisService
    engine: AsyncEngine | None = None


def build_runtime(settings: Settings) -> Runtime:
    """Load secrets, model catalogue, engine, upload folder and services; raise if any is missing."""
    secrets = load_secrets(settings.master_key_file, settings.jwt_secret_file)
    cipher = FernetCipher(secrets.master_key)
    registry = build_default_registry()  # a broken models.json stops startup too
    storage = UploadStorage(settings.uploads_dir)  # no AITY_UPLOADS_DIR stops startup
    storage.root.mkdir(parents=True, exist_ok=True)  # an unusable folder stops startup
    engine = make_engine(settings.database_url)  # validates the URL; nothing connects yet
    uow_factory = make_uow_factory(make_session_factory(engine))
    apikey_service = ApiKeyService(uow_factory, cipher, registry=registry)
    return Runtime(
        jwt_secret=secrets.jwt_secret,
        uow_factory=uow_factory,
        registry=registry,
        storage=storage,
        auth_service=AuthService(uow_factory),
        apikey_service=apikey_service,
        session_service=SessionService(uow_factory, storage),
        document_service=DocumentService(uow_factory, storage),
        analysis_service=AnalysisService(uow_factory, storage, apikey_service, registry=registry),
        engine=engine,
    )


async def close_runtime(runtime: Runtime) -> None:
    """Release the database connections, if the runtime owns an engine."""
    if runtime.engine is not None:
        await runtime.engine.dispose()


__all__ = ["Runtime", "build_runtime", "close_runtime"]
