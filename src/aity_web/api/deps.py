"""FastAPI dependencies: the startup runtime, its services and the logged-in user."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from aity_web.api.cookies import SESSION_COOKIE, clear_session_cookie_header
from aity_web.api.errors import ApiError
from aity_web.api.runtime import Runtime
from aity_web.api.settings import Settings
from aity_web.api.tokens import TokenError, decode_token
from aity_web.llm.registry import LLMProviderRegistry
from aity_web.models import User
from aity_web.services.analysis_service import AnalysisService
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.comparison_service import ComparisonService
from aity_web.services.document_service import DocumentService
from aity_web.services.export_service import ExportService
from aity_web.services.jobs import JobRunner
from aity_web.services.session_service import SessionService
from aity_web.services.synthesis_service import SynthesisService


def get_runtime(request: Request) -> Runtime:
    """Return the runtime built at startup; raise if the app was not started."""
    runtime = getattr(request.app.state, "runtime", None)
    if runtime is None:
        raise RuntimeError("the API runtime is not available: the app has not started")
    return runtime


def get_settings(request: Request) -> Settings:
    """Return the settings the app was created with."""
    return request.app.state.settings


def get_registry(request: Request) -> LLMProviderRegistry:
    """Return the shared provider registry (model catalogue and pinned models)."""
    return get_runtime(request).registry


def get_session_service(request: Request) -> SessionService:
    """Return the shared SessionService."""
    return get_runtime(request).session_service


def get_document_service(request: Request) -> DocumentService:
    """Return the shared DocumentService."""
    return get_runtime(request).document_service


def get_analysis_service(request: Request) -> AnalysisService:
    """Return the shared AnalysisService."""
    return get_runtime(request).analysis_service


def get_comparison_service(request: Request) -> ComparisonService:
    """Return the shared ComparisonService."""
    return get_runtime(request).comparison_service


def get_synthesis_service(request: Request) -> SynthesisService:
    """Return the shared SynthesisService."""
    return get_runtime(request).synthesis_service


def get_export_service(request: Request) -> ExportService:
    """Return an ExportService on the shared unit of work (stateless, built per request)."""
    return ExportService(get_runtime(request).uow_factory)


def get_job_runner(request: Request) -> JobRunner:
    """Return the shared JobRunner."""
    return get_runtime(request).job_runner


def get_auth_service(request: Request) -> AuthService:
    """Return the shared AuthService."""
    return get_runtime(request).auth_service


def get_apikey_service(request: Request) -> ApiKeyService:
    """Return the shared ApiKeyService."""
    return get_runtime(request).apikey_service


async def user_from_token(runtime: Runtime, token: str) -> User | None:
    """Return the token's user; None if the token is invalid, expired or revoked, or the user is gone."""
    try:
        claims = decode_token(token, runtime.jwt_secret)
    except TokenError:
        return None
    return await runtime.auth_service.user_for_token(
        user_id=claims.user_id, issued_at=claims.issued_at
    )


async def get_current_user(request: Request) -> User:
    """Return the logged-in user from the session cookie, or answer 401 not_authenticated."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _not_authenticated(clear_cookie=False)
    user = await user_from_token(get_runtime(request), token)
    if user is None:  # a stale cookie: tell the browser to drop it (JavaScript cannot)
        raise _not_authenticated(clear_cookie=True)
    return user


def _not_authenticated(*, clear_cookie: bool) -> ApiError:
    """The 401 answer for a missing, invalid, expired or revoked login."""
    headers = {"Set-Cookie": clear_session_cookie_header()} if clear_cookie else None
    return ApiError(401, "not_authenticated", "Log in to continue.", headers=headers)


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
RegistryDep = Annotated[LLMProviderRegistry, Depends(get_registry)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
ApiKeyServiceDep = Annotated[ApiKeyService, Depends(get_apikey_service)]
SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]
DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]
AnalysisServiceDep = Annotated[AnalysisService, Depends(get_analysis_service)]
ComparisonServiceDep = Annotated[ComparisonService, Depends(get_comparison_service)]
SynthesisServiceDep = Annotated[SynthesisService, Depends(get_synthesis_service)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
JobRunnerDep = Annotated[JobRunner, Depends(get_job_runner)]
CurrentUser = Annotated[User, Depends(get_current_user)]

__all__ = [
    "AnalysisServiceDep",
    "ApiKeyServiceDep",
    "AuthServiceDep",
    "ComparisonServiceDep",
    "CurrentUser",
    "DocumentServiceDep",
    "ExportServiceDep",
    "JobRunnerDep",
    "RegistryDep",
    "RuntimeDep",
    "SessionServiceDep",
    "SettingsDep",
    "SynthesisServiceDep",
    "get_analysis_service",
    "get_apikey_service",
    "get_auth_service",
    "get_comparison_service",
    "get_current_user",
    "get_document_service",
    "get_export_service",
    "get_job_runner",
    "get_registry",
    "get_runtime",
    "get_session_service",
    "get_settings",
    "get_synthesis_service",
    "user_from_token",
]
