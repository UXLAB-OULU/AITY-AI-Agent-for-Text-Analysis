"""Shared helpers for the API tests: an in-memory runtime, a fake registry and an httpx client."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI

from aity_web.api.readiness import Readiness
from aity_web.api.runtime import Runtime
from aity_web.llm.registry import LLMProviderRegistry, build_default_registry
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.analysis_service import AnalysisService
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.comparison_service import ComparisonService
from aity_web.services.crypto import FernetCipher
from aity_web.services.document_service import DocumentService
from aity_web.services.jobs import JobRunner
from aity_web.services.session_service import SessionService
from aity_web.services.synthesis_service import SynthesisService
from aity_web.services.upload_storage import UploadStorage

from _service_fixtures import TEST_BCRYPT_ROUNDS, StepClock

BASE_URL = "https://test"  # https so the Secure cookie is sent (ADR-005 §6.8)
PASSWORD = "correct horse battery"

# one folder for the whole run, removed at exit; each runtime gets its own sub-folder
_UPLOADS = tempfile.TemporaryDirectory(prefix="aity-api-tests-")
_ALL_READY = object()  # make_runtime() default: readiness checks that all pass


class FakeKeyRegistry:
    """Stands in for LLMProviderRegistry.check_api_key; records calls, raises `error` if set."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.error: BaseException | None = None

    async def check_api_key(self, name: str, api_key: str) -> None:
        self.calls.append((name, api_key))
        if self.error is not None:
            raise self.error


def make_runtime(
    store: InMemoryStore | None = None,
    *,
    registry: FakeKeyRegistry | None = None,
    uploads_dir: Path | None = None,
    providers: LLMProviderRegistry | None = None,
    runner: JobRunner | None = None,
    shim=None,
    readiness: Readiness | None | object = _ALL_READY,
) -> Runtime:
    """A runtime on the in-memory fakes with a fresh master key, JWT secret and upload folder.

    `registry` stands in for key checks only; `providers` is the catalogue registry behind
    GET /providers and the analysis, comparison and synthesis services (the real one by
    default; it makes no calls);
    `runner` is the job runner (a fresh one by default); `shim` stands in for the Ollama
    tracking shim of AITY Built-in runs; `readiness` the /health/ready checks (all passing
    by default, None for a runtime without checks).
    """
    store = store or InMemoryStore(clock=StepClock())
    storage = UploadStorage(uploads_dir or Path(_UPLOADS.name) / uuid4().hex)
    providers = providers or build_default_registry()
    runner = runner or JobRunner()
    apikeys = ApiKeyService(
        store.uow_factory,
        FernetCipher(Fernet.generate_key()),
        registry=registry or FakeKeyRegistry(),  # type: ignore[arg-type]
        jobs=runner.store,
    )
    return Runtime(
        jwt_secret=os.urandom(32),
        uow_factory=store.uow_factory,
        registry=providers,
        storage=storage,
        auth_service=AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS),
        apikey_service=apikeys,
        session_service=SessionService(store.uow_factory, storage, jobs=runner.store),
        document_service=DocumentService(
            store.uow_factory, storage, clock=StepClock(), jobs=runner.store
        ),
        analysis_service=AnalysisService(
            store.uow_factory, storage, apikeys, registry=providers, runner=runner, shim=shim
        ),
        comparison_service=ComparisonService(
            store.uow_factory, apikeys, registry=providers, runner=runner
        ),
        synthesis_service=SynthesisService(
            store.uow_factory, apikeys, registry=providers, runner=runner
        ),
        job_runner=runner,
        readiness=_passing_readiness() if readiness is _ALL_READY else readiness,  # type: ignore[arg-type]
    )


def _passing_readiness() -> Readiness:
    """Readiness checks that all pass without a database, Ollama or disk."""
    async def ok() -> None:
        return None

    async def models() -> set[str]:
        return {"qwen3.5:4b"}

    return Readiness(database=ok, uploads_dir=ok, ollama_models=models, pinned_model="qwen3.5:4b")


def client_for(app: FastAPI, *, raise_app_exceptions: bool = True) -> httpx.AsyncClient:
    """An AsyncClient that calls the app in-process (lifespan is not run)."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    return httpx.AsyncClient(transport=transport, base_url=BASE_URL)


async def register(
    client: httpx.AsyncClient, username: str = "mintu", password: str = PASSWORD
) -> dict:
    """Create an account through the API (the client keeps the cookie) and return the body."""
    response = await client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()


def assert_error(response: httpx.Response, status: int, code: str) -> dict:
    """Check the single error shape and return the error object."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]
