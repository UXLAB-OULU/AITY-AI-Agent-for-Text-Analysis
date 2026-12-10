"""Objects built once at startup: secrets, cipher, database engine, storage, job runner,
services and readiness checks."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncEngine

from aity_web.api.readiness import Readiness, build_readiness
from aity_web.api.settings import Settings
from aity_web.db.engine import make_engine, make_session_factory
from aity_web.db.uow import make_uow_factory
from aity_web.llm.registry import LLMProviderRegistry, build_default_registry
from aity_web.services._common import UowFactory
from aity_web.services.analysis_service import AnalysisService
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.comparison_service import ComparisonService
from aity_web.services.crypto import FernetCipher, load_invite_code, load_secrets
from aity_web.services.document_service import DocumentService
from aity_web.services.jobs import JobRunner
from aity_web.services.session_service import SessionService
from aity_web.services.synthesis_service import SynthesisService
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
    comparison_service: ComparisonService
    synthesis_service: SynthesisService
    job_runner: JobRunner
    engine: AsyncEngine | None = None
    readiness: Readiness | None = None  # None: /health/ready answers 503


def build_runtime(settings: Settings) -> Runtime:
    """Load secrets (and the invite code if set), model catalogue, engine, upload folder and
    services; raise if any is missing."""
    secrets = load_secrets(settings.master_key_file, settings.jwt_secret_file)
    cipher = FernetCipher(secrets.master_key)
    invite_code = (  # read once; a changed file takes effect on the next restart
        load_invite_code(settings.invite_code_file) if settings.invite_code_file else None
    )
    registry = build_default_registry()  # a broken models.json stops startup too
    storage = UploadStorage(settings.uploads_dir)  # no AITY_UPLOADS_DIR stops startup
    storage.root.mkdir(parents=True, exist_ok=True)  # an unusable folder stops startup
    engine = make_engine(settings.database_url)  # validates the URL; nothing connects yet
    uow_factory = make_uow_factory(make_session_factory(engine))
    runner = JobRunner()  # in-memory job store (ADR-006 §4.5)
    jobs = runner.store
    apikey_service = ApiKeyService(uow_factory, cipher, registry=registry, jobs=jobs)
    return Runtime(
        jwt_secret=secrets.jwt_secret,
        uow_factory=uow_factory,
        registry=registry,
        storage=storage,
        auth_service=AuthService(uow_factory, invite_code=invite_code),
        apikey_service=apikey_service,
        session_service=SessionService(uow_factory, storage, jobs=jobs),
        document_service=DocumentService(uow_factory, storage, jobs=jobs),
        analysis_service=AnalysisService(
            uow_factory, storage, apikey_service, registry=registry, runner=runner
        ),
        comparison_service=ComparisonService(
            uow_factory, apikey_service, registry=registry, runner=runner
        ),
        synthesis_service=SynthesisService(
            uow_factory, apikey_service, registry=registry, runner=runner
        ),
        job_runner=runner,
        engine=engine,
        readiness=build_readiness(engine=engine, uploads_root=storage.root, registry=registry),
    )


async def close_runtime(runtime: Runtime) -> None:
    """Release the database connections, if the runtime owns an engine."""
    if runtime.engine is not None:
        await runtime.engine.dispose()


__all__ = ["Runtime", "build_runtime", "close_runtime"]
