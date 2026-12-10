"""App factory: startup loading, docs toggle, /api/v1 router and the error shape."""

from __future__ import annotations

import logging

import pytest
from cryptography.fernet import Fernet
from pydantic import BaseModel, Field

from aity_web.api import create_app
from aity_web.api.errors import PROVIDER_ERROR_STATUS, ApiError
from aity_web.api.runtime import Runtime
from aity_web.api.settings import Settings
from aity_web.db.engine import DatabaseConfigError
from aity_web.llm.errors import ProviderError
from aity_web.repositories.base import NotFoundError
from aity_web.services.analysis_service import DocumentGoneError
from aity_web.services.apikey_service import (
    InvalidApiKeyError,
    StoredKeyUnreadableError,
    UnsupportedKeyProviderError,
)
from aity_web.services.crypto import SecretFileError
from aity_web.services.upload_storage import UploadsDirNotConfiguredError

from _api_fixtures import client_for, make_runtime

pytestmark = pytest.mark.asyncio

DB_URL = "postgresql://aity:not-used@127.0.0.1:5432/aity"

def _assert_error(response, status: int, code: str) -> dict:
    """Check the single error shape and return the error object."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]


@pytest.fixture(autouse=True)
def _restore_logging():
    """Startup calls configure_logging(); put the root and uvicorn loggers back afterwards."""
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    names = ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore")
    others = {n: (list(logging.getLogger(n).handlers), logging.getLogger(n).propagate,
                  logging.getLogger(n).disabled, logging.getLogger(n).level) for n in names}
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    for n, (handlers, propagate, disabled, level) in others.items():
        logger = logging.getLogger(n)
        logger.handlers[:] = handlers
        logger.propagate, logger.disabled = propagate, disabled
        logger.setLevel(level)


@pytest.fixture
def secret_files(tmp_path):
    master = tmp_path / "master.key"
    master.write_bytes(Fernet.generate_key() + b"\n")
    jwt = tmp_path / "jwt_secret"
    jwt.write_bytes(b"j" * 40)
    return master, jwt


# --- startup ---


async def test_startup_loads_runtime_and_shutdown_releases_it(secret_files, tmp_path):
    master, jwt = secret_files
    uploads = tmp_path / "var" / "uploads"
    app = create_app(Settings(
        master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL, uploads_dir=uploads,
    ))
    assert app.state.runtime is None
    async with app.router.lifespan_context(app):
        runtime = app.state.runtime
        assert isinstance(runtime, Runtime)
        assert runtime.engine is not None
        assert runtime.jwt_secret == b"j" * 40
        assert "j" * 40 not in repr(runtime)
        assert runtime.storage.root == uploads.resolve() and uploads.is_dir()  # created at startup
    assert app.state.runtime is None


async def test_lifespan_starts_the_job_runner_and_stops_it_before_the_engine(
    secret_files, tmp_path, monkeypatch
):
    import aity_web.api.app as app_module
    from aity_web.services.jobs import JobRunner

    events: list[str] = []
    monkeypatch.setattr(app_module, "init_ecologits", lambda: events.append("ecologits"))
    original_close = app_module.close_runtime

    async def close(runtime):
        events.append("close_runtime")
        await original_close(runtime)

    async def start(self):
        events.append("runner.start")

    async def shutdown(self, wait_s=45.0):
        events.append(f"runner.shutdown({wait_s:g})")

    monkeypatch.setattr(app_module, "close_runtime", close)
    monkeypatch.setattr(JobRunner, "start", start)
    monkeypatch.setattr(JobRunner, "shutdown", shutdown)
    master, jwt = secret_files
    app = create_app(Settings(
        master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL,
        uploads_dir=tmp_path / "uploads",
    ))
    async with app.router.lifespan_context(app):
        runtime = app.state.runtime
        assert isinstance(runtime.job_runner, JobRunner)
        assert runtime.analysis_service._runner is runtime.job_runner
        assert events == ["ecologits", "runner.start"]
    assert events == ["ecologits", "runner.start", "runner.shutdown(45)", "close_runtime"]


async def test_startup_fails_without_master_key(secret_files, tmp_path):
    _, jwt = secret_files
    app = create_app(Settings(
        master_key_file=tmp_path / "missing.key", jwt_secret_file=jwt, database_url=DB_URL,
    ))
    with pytest.raises(SecretFileError, match="master key"):
        async with app.router.lifespan_context(app):
            pass


async def test_startup_fails_with_malformed_master_key(secret_files):
    master, jwt = secret_files
    master.write_text("not-a-fernet-key")
    app = create_app(Settings(master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL))
    with pytest.raises(SecretFileError, match="Fernet"):
        async with app.router.lifespan_context(app):
            pass


async def test_startup_fails_with_short_jwt_secret(secret_files):
    master, jwt = secret_files
    jwt.write_bytes(b"short")
    app = create_app(Settings(master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL))
    with pytest.raises(SecretFileError, match="JWT secret"):
        async with app.router.lifespan_context(app):
            pass


async def test_startup_reads_the_invite_code_and_sets_up_logging(secret_files, tmp_path):
    master, jwt = secret_files
    invite = tmp_path / "invite_code"
    invite.write_text("i" * 24 + "\n")
    app = create_app(Settings(
        master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL,
        uploads_dir=tmp_path / "uploads", invite_code_file=invite, log_level="WARNING",
    ))
    async with app.router.lifespan_context(app):
        assert app.state.runtime.auth_service.invite_required is True
        ours = [h for h in logging.getLogger().handlers if getattr(h, "_aity_handler", False)]
        assert len(ours) == 1 and logging.getLogger().level == logging.WARNING


async def test_startup_without_invite_setting_leaves_registration_open(secret_files, tmp_path):
    master, jwt = secret_files
    app = create_app(Settings(
        master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL,
        uploads_dir=tmp_path / "uploads",
    ))
    async with app.router.lifespan_context(app):
        assert app.state.runtime.auth_service.invite_required is False


@pytest.mark.parametrize("content", [None, b"", b"too-short", b"\xff" * 30])
async def test_startup_fails_with_missing_or_bad_invite_code(secret_files, tmp_path, content):
    master, jwt = secret_files
    invite = tmp_path / "invite_code"
    if content is not None:
        invite.write_bytes(content)
    app = create_app(Settings(
        master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL,
        uploads_dir=tmp_path / "uploads", invite_code_file=invite,
    ))
    with pytest.raises(SecretFileError, match="invite code"):
        async with app.router.lifespan_context(app):
            pass


async def test_startup_fails_without_database_url(secret_files, monkeypatch, tmp_path):
    monkeypatch.delenv("AITY_DATABASE_URL", raising=False)
    master, jwt = secret_files
    app = create_app(Settings(master_key_file=master, jwt_secret_file=jwt, uploads_dir=tmp_path))
    with pytest.raises(DatabaseConfigError):
        async with app.router.lifespan_context(app):
            pass


async def test_startup_fails_without_uploads_dir(secret_files, monkeypatch):
    monkeypatch.delenv("AITY_UPLOADS_DIR", raising=False)
    master, jwt = secret_files
    app = create_app(Settings(master_key_file=master, jwt_secret_file=jwt, database_url=DB_URL))
    with pytest.raises(UploadsDirNotConfiguredError):
        async with app.router.lifespan_context(app):
            pass


async def test_injected_runtime_is_used_as_is():
    runtime = make_runtime()
    app = create_app(Settings(), runtime=runtime)
    async with app.router.lifespan_context(app):
        assert app.state.runtime is runtime
    assert app.state.runtime is runtime  # the caller owns it


async def test_create_app_reads_settings_from_env(monkeypatch):
    monkeypatch.setenv("AITY_API_DOCS", "1")
    app = create_app(runtime=make_runtime())
    assert app.state.settings.docs_enabled is True


# --- router and docs ---


async def test_health_under_api_v1():
    async with client_for(create_app(Settings(), runtime=make_runtime())) as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/docs", "/api/openapi.json", "/docs", "/openapi.json", "/redoc"])
async def test_docs_off_by_default(path):
    async with client_for(create_app(Settings(), runtime=make_runtime())) as client:
        response = await client.get(path)
    _assert_error(response, 404, "not_found")


async def test_docs_on_when_enabled():
    app = create_app(Settings(docs_enabled=True), runtime=make_runtime())
    async with client_for(app) as client:
        assert (await client.get("/api/docs")).status_code == 200
        spec = (await client.get("/api/openapi.json")).json()
    assert "/api/v1/health" in spec["paths"]


# --- error shape ---


class _Body(BaseModel):
    api_key: str = Field(min_length=50)
    count: int


@pytest.fixture
def error_app():
    app = create_app(Settings(), runtime=make_runtime())

    def raiser(exc: Exception):
        async def route():
            raise exc
        return route

    cases = {
        "not-found": NotFoundError("session 1234-secret-id"),
        "doc-gone": DocumentGoneError("gone"),
        "unreadable": StoredKeyUnreadableError("cannot decrypt"),
        "invalid-key": InvalidApiKeyError("the API key is empty"),
        "unsupported": UnsupportedKeyProviderError("AITY Built-in does not use an API key"),
        "api-error": ApiError(401, "not_authenticated", "Log in first.", headers={"X-T": "1"}),
        "crash": RuntimeError("sk-proj-leaky-secret"),
        "provider-auth": ProviderError("auth", "openai", status_code=401),
        "provider-rate": ProviderError("rate_limit", "openai", status_code=429, retry_after_s=2.2),
        "provider-quota": ProviderError(
            "rate_limit", "openai", status_code=429, retry_after_s=5, quota_exhausted=True
        ),
        "provider-down": ProviderError("unavailable", "anthropic", status_code=529, retry_after_s=7),
        "provider-bad": ProviderError("bad_request", "gemini", status_code=400),
    }
    for name, exc in cases.items():
        app.add_api_route(f"/boom/{name}", raiser(exc), methods=["GET"])

    async def validate(body: _Body):
        return {}

    app.add_api_route("/boom/validate", validate, methods=["POST"])
    return app


async def _get(app, path, **kwargs):
    async with client_for(app, **kwargs) as client:
        return await client.get(path)


async def test_not_found_hides_details(error_app):
    err = _assert_error(await _get(error_app, "/boom/not-found"), 404, "not_found")
    assert "1234" not in err["message"]
    _assert_error(await _get(error_app, "/boom/doc-gone"), 404, "not_found")


async def test_stored_key_unreadable_is_409_not_422(error_app):
    _assert_error(await _get(error_app, "/boom/unreadable"), 409, "stored_key_unreadable")


async def test_api_key_errors_are_422(error_app):
    err = _assert_error(await _get(error_app, "/boom/invalid-key"), 422, "invalid_api_key")
    assert err["message"] == "the API key is empty"
    _assert_error(await _get(error_app, "/boom/unsupported"), 422, "unsupported_provider")


async def test_api_error_keeps_status_code_and_headers(error_app):
    response = await _get(error_app, "/boom/api-error")
    err = _assert_error(response, 401, "not_authenticated")
    assert err["message"] == "Log in first."
    assert response.headers["X-T"] == "1"


@pytest.mark.parametrize(
    ("path", "status", "code", "retry_after"),
    [
        ("/boom/provider-auth", 400, "provider_auth", None),
        ("/boom/provider-rate", 429, "provider_rate_limit", "3"),
        ("/boom/provider-quota", 429, "provider_rate_limit", None),
        ("/boom/provider-down", 503, "provider_unavailable", "7"),
        ("/boom/provider-bad", 502, "provider_bad_request", None),
    ],
)
async def test_provider_errors_map_by_kind(error_app, path, status, code, retry_after):
    response = await _get(error_app, path)
    err = _assert_error(response, status, code)
    assert response.headers.get("Retry-After") == retry_after
    assert "HTTP" not in err["message"] or code == "provider_bad_request"


async def test_provider_status_table_covers_every_kind():
    from aity_web.llm.errors import PROVIDER_ERROR_KINDS

    assert set(PROVIDER_ERROR_STATUS) == set(PROVIDER_ERROR_KINDS)


async def test_unhandled_error_is_500_and_leaks_nothing(error_app, caplog):
    with caplog.at_level(logging.ERROR, logger="aity_web.api.errors"):
        response = await _get(error_app, "/boom/crash", raise_app_exceptions=False)
    err = _assert_error(response, 500, "internal_error")
    assert "leaky" not in response.text
    assert "RuntimeError" in caplog.text and "leaky" not in caplog.text
    assert err["message"] == "Internal server error."


async def test_validation_error_never_echoes_input(error_app):
    async with client_for(error_app) as client:
        response = await client.post(
            "/boom/validate", json={"api_key": "sk-should-not-echo", "count": "x"}
        )
    err = _assert_error(response, 422, "validation_error")
    assert "body.api_key" in err["message"] and "body.count" in err["message"]
    assert "sk-should-not-echo" not in response.text


async def test_malformed_json_is_validation_error(error_app):
    async with client_for(error_app) as client:
        response = await client.post(
            "/boom/validate", content=b"{not json", headers={"Content-Type": "application/json"}
        )
    _assert_error(response, 422, "validation_error")


async def test_unknown_route_and_wrong_method_use_the_shape():
    app = create_app(Settings(), runtime=make_runtime())
    async with client_for(app) as client:
        _assert_error(await client.get("/api/v1/nope"), 404, "not_found")
        response = await client.delete("/api/v1/health")
    _assert_error(response, 405, "method_not_allowed")
    assert "GET" in response.headers["Allow"]


# --- job errors (ADR-006 §7.3) ---


async def test_every_job_error_has_its_status_and_code():
    from uuid import uuid4

    from aity_web.api.errors import JOB_ERROR_ANSWERS
    from aity_web.llm.catalog import ModelNotActiveError, UnknownModelError, UnknownProviderError
    from aity_web.services.analysis_service import MissingApiKeyError
    from aity_web.services.jobs import DuplicateJobError, HasQueuedJobsError

    app = create_app(Settings(), runtime=make_runtime())
    blocking = [uuid4(), uuid4()]
    cases: dict[str, tuple[Exception, int, str]] = {}
    for cls, (status, code) in JOB_ERROR_ANSWERS.items():
        exc = HasQueuedJobsError(blocking) if cls is HasQueuedJobsError else (
            DuplicateJobError(uuid4()) if cls is DuplicateJobError else cls()
        )
        cases[code] = (exc, status, code)
    cases["unknown_provider"] = (UnknownProviderError("provider 'x' is not registered"), 422, "unknown_model")
    cases["unknown_model"] = (UnknownModelError("internal detail"), 422, "unknown_model")
    cases["model_not_active"] = (ModelNotActiveError("ollama: model 'g' is not active (the operator runs 'q')"),
                                 422, "model_not_active")
    cases["missing_api_key"] = (MissingApiKeyError("no gemini key"), 422, "missing_api_key")

    def raiser(exc):
        async def route():
            raise exc
        return route

    for name, (exc, _, _) in cases.items():
        app.add_api_route(f"/boom/{name}", raiser(exc), methods=["GET"])

    async with client_for(app) as client:
        for name, (exc, status, code) in cases.items():
            response = await client.get(f"/boom/{name}")
            assert response.status_code == status, (name, response.text)
            error = response.json()["error"]
            assert error["code"] == code and error["message"], name
            if code == "has_queued_jobs":
                assert error["job_ids"] == [str(j) for j in blocking]
            else:
                assert "job_ids" not in error, name
