"""Analysis service: analyze() makes one provider call; AnalysisService stores results for
documents.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from typing import Any, Literal
from uuid import UUID, uuid4

import httpx
from pydantic import ValidationError

from aity_web.llm.errors import ProviderError
from aity_web.llm.providers.base import FinishReason, ProviderResponse
from aity_web.llm.prompts import RenderedPrompt, render_prompt, with_retry_suffix
from aity_web.llm.registry import LLMProviderRegistry, ModelHandle, build_default_registry
from aity_web.llm.types import TokenUsage
from aity_web.models.analysis_payload import (
    LLMAnalysisPayload,
    llm_analysis_payload_schema,
    normalize_payload,
    payload_issues,
)
from aity_web.models._result_rules import RETRYABLE_FAILURE_KINDS, FailureKind
from aity_web.models.analysis_result import AnalysisResult
from aity_web.models.document import Document
from aity_web.models.llm_config import DEFAULT_PROMPT_VARIANT, LLMConfig
from aity_web.models.sustainability import SustainabilityMetrics
from aity_web.repositories.base import ConflictError, NotFoundError
from aity_web.services._common import Clock, UowFactory, utc_now
from aity_web.services.apikey_service import ApiKeyService, StoredKeyUnreadableError
from aity_web.services.cache_key import CACHE_KEY_VERSION, clean_text, content_hash, text_sha256
from aity_web.services.jobs import (
    Job,
    JobFailure,
    JobRunner,
    NotRetryableError,
    RunOutcome,
    ensure_unused,
)
from aity_web.services.ollama_track_shim import OllamaTrackShim
from aity_web.services.sustainability import collect, init_ecologits, wall_clock
from aity_web.services.upload_storage import UploadStorage

log = logging.getLogger(__name__)

AnalysisStatus = Literal["ok", "partial", "failed"]

ANALYSIS_PROMPT_VARIANT = DEFAULT_PROMPT_VARIANT
"""Prompt variant used for analyses, set by the operator."""

_RAW_LOG_CHARS = 2000


class MissingApiKeyError(ValueError):
    """A BYOK provider was called without an API key."""


class DocumentTextError(RuntimeError):
    """The stored document text is missing, unreadable or changed since upload."""


class DocumentGoneError(NotFoundError):
    """The document was deleted while the analysis ran; the result was not saved."""


class SessionGoneError(NotFoundError):
    """The session was deleted between submit and the start of the job."""


class ResultGoneError(NotFoundError):
    """The row a retry overwrites was deleted before the retry could write it."""


@dataclass(frozen=True, slots=True)
class AnalysisOutcome:
    """Outcome of one provider analysis, before it becomes a stored AnalysisResult."""

    status: AnalysisStatus
    provider: str
    model: str
    prompt_variant: str
    prompt_profile: str
    sustainability: SustainabilityMetrics
    payload: LLMAnalysisPayload | None = None
    issues: tuple[str, ...] = ()
    error: str | None = None
    finish_reason: FinishReason | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    # failed outcomes only; None is stored as "other" (analyze() always sets it)
    failure_kind: FailureKind | None = None

    @property
    def ok(self) -> bool:
        """True unless the analysis failed."""
        return self.status != "failed"


@lru_cache(maxsize=1)
def default_registry() -> LLMProviderRegistry:
    """Return the shared provider registry, built on first use."""
    return build_default_registry()


async def analyze(
    text: str,
    config: LLMConfig,
    api_key: str | None = None,
    *,
    registry: LLMProviderRegistry | None = None,
    shim: OllamaTrackShim | None = None,
    retry: bool = False,
) -> AnalysisOutcome:
    """Analyse one document with the provider, model and prompt in config; retry adds the JSON-only suffix."""
    registry = registry or default_registry()
    handle = registry.create(config.provider, config.model)

    if handle.requires_api_key:
        if not api_key:
            raise MissingApiKeyError(f"{config.provider}: an API key is required")
    else:
        api_key = None  # AITY Built-in never receives a key

    prompt = render_prompt(config.prompt_variant, text, profile=handle.prompt_profile)
    if retry:
        prompt = with_retry_suffix(prompt)
    init_ecologits()  # the app calls it at startup; kept for callers outside the app (no-op after the first)

    resp: ProviderResponse | None = None
    call_error: Exception | None = None
    track: dict[str, Any] | None = None

    if config.provider == "ollama":
        async with _shim_scope(shim) as active_shim:
            track_id = await active_shim.start()
            try:
                with wall_clock() as timer:
                    resp, call_error = await _call(handle, api_key, prompt)
            finally:
                track = await active_shim.stop(track_id, handle.model)
    else:
        with wall_clock() as timer:
            resp, call_error = await _call(handle, api_key, prompt)

    metrics = collect(config.provider, resp, timer.seconds or 0.0, ollama_track_result=track)
    base = dict(
        provider=config.provider,
        model=handle.model,
        prompt_variant=prompt.variant,
        prompt_profile=prompt.profile,
        sustainability=metrics,
    )

    if call_error is not None:
        return AnalysisOutcome(
            status="failed", error=_call_error_text(call_error), failure_kind="other", **base
        )

    assert resp is not None
    base.update(finish_reason=resp.finish_reason, usage=resp.usage)

    failure = _response_failure(resp)
    if failure:
        error, kind = failure
        return AnalysisOutcome(status="failed", error=error, failure_kind=kind, **base)

    try:
        payload = normalize_payload(LLMAnalysisPayload.model_validate(resp.structured))
    except ValidationError as exc:
        log.warning(
            "%s/%s: output does not validate as LLMAnalysisPayload (%d errors): %s",
            config.provider, handle.model, exc.error_count(), resp.text[:_RAW_LOG_CHARS],
        )
        return AnalysisOutcome(
            status="failed",
            error=f"output does not match the analysis schema ({exc.error_count()} errors)",
            failure_kind="schema_mismatch",
            **base,
        )

    issues = tuple(payload_issues(payload))
    return AnalysisOutcome(
        status="partial" if issues else "ok", payload=payload, issues=issues, **base
    )


# --- helpers ---


async def _call(
    handle: ModelHandle, api_key: str | None, prompt: RenderedPrompt
) -> tuple[ProviderResponse | None, Exception | None]:
    """Run the adapter and return its response or its exception instead of raising."""
    try:
        resp = await handle.complete(
            api_key=api_key,
            messages=list(prompt.messages),
            system_prompt=prompt.system_prompt,
            response_schema=llm_analysis_payload_schema(),
        )
        return resp, None
    except Exception as exc:  # ProviderError from ModelHandle, or an unexpected error
        log.warning("%s/%s: provider call failed: %s", handle.provider, handle.model, exc, exc_info=True)
        return None, exc


def _call_error_text(exc: Exception) -> str:
    """Return a sanitised error text for a failed provider call."""
    if isinstance(exc, ProviderError):
        return exc.user_message
    return f"provider call failed ({type(exc).__name__})"


def _response_failure(resp: ProviderResponse) -> tuple[str, FailureKind] | None:
    """Return why a response cannot yield a payload and its failure kind, or None if it can."""
    if resp.finish_reason == "length":
        return "output hit the token limit", "length"
    if resp.finish_reason == "content_filter":
        return "the provider blocked the request or the output", "other"
    if resp.structured is None:
        log.warning("unparseable model output (%d chars): %s", len(resp.text), resp.text[:_RAW_LOG_CHARS])
        return "output was not valid JSON", "invalid_json"
    return None


@asynccontextmanager
async def _shim_scope(shim: OllamaTrackShim | None) -> AsyncGenerator[OllamaTrackShim]:
    """Yield the injected shim, or a temporary one with its own httpx client."""
    if shim is not None:
        yield shim
        return
    async with httpx.AsyncClient() as client:
        yield OllamaTrackShim(client)


# --- run_analysis(): the stored-document path (ADR-004 §7.4) ---


def outcome_to_result(
    outcome: AnalysisOutcome,
    *,
    analysis_id: UUID,
    document: Document,
    content_hash: str,
    created_at: datetime,
    finished_at: datetime,
    cache_key_version: int = CACHE_KEY_VERSION,
) -> AnalysisResult:
    """Map an AnalysisOutcome to the AnalysisResult row that gets stored."""
    if outcome.status == "failed":
        token_usage = outcome.usage if outcome.finish_reason is not None else None
        error = outcome.error or "analysis failed"
        failure_kind = outcome.failure_kind or "other"
    else:
        token_usage = outcome.usage
        error = "; ".join(outcome.issues) if outcome.status == "partial" else None
        failure_kind = None
    return AnalysisResult(
        analysis_id=analysis_id,
        session_id=document.session_id,
        document_id=document.id,
        user_id=document.user_id,
        provider=outcome.provider,
        model=outcome.model,
        prompt_variant=outcome.prompt_variant,
        payload=outcome.payload if outcome.status != "failed" else None,
        token_usage=token_usage,
        sustainability=outcome.sustainability,
        content_hash=content_hash,
        cache_key_version=cache_key_version,
        truncated=False,  # ADR-007
        status=outcome.status,
        error=error,
        failure_kind=failure_kind,
        created_at=created_at,
        finished_at=finished_at,
    )


#: JobFailure message per guard or execute error (ADR-006 §7.3); user-safe.
_JOB_FAILURES: tuple[tuple[type[Exception], str, str], ...] = (
    (ResultGoneError, "result_gone", "The result was deleted before the retry could finish."),
    (SessionGoneError, "session_gone", "The session was deleted before the job could finish."),
    (DocumentGoneError, "document_gone", "The document was deleted before the job could finish."),
    (DocumentTextError, "document_text_error",
     "The document's stored text could not be read. Upload the document again."),
    (MissingApiKeyError, "missing_api_key",
     "No API key is saved for this provider. Add one, then start again."),
    (StoredKeyUnreadableError, "stored_key_unreadable",
     "The saved API key can no longer be read. Enter it again, then start again."),
)


@dataclass(frozen=True, slots=True)
class _Plan:
    """What submit checked: the user, the document and the request to run."""

    user_id: UUID
    document: Document
    config: LLMConfig
    requires_api_key: bool


class AnalysisService:
    """Submits, runs and stores analyses of stored documents."""

    def __init__(
        self,
        uow_factory: UowFactory,
        storage: UploadStorage,
        apikeys: ApiKeyService,
        *,
        registry: LLMProviderRegistry | None = None,
        shim: OllamaTrackShim | None = None,
        runner: JobRunner | None = None,
        clock: Clock = utc_now,
        new_id: Callable[[], UUID] = uuid4,
    ) -> None:
        """Create the service; the job runner is needed by submit and blocks deletes of rows in use."""
        self._uow_factory = uow_factory
        self._storage = storage
        self._apikeys = apikeys
        self._registry = registry
        self._shim = shim
        self._runner = runner
        self._clock = clock
        self._new_id = new_id

    # --- submit (ADR-006 §4.3): checks the user can act on, then a job ---

    async def submit_analysis(
        self, *, user_id: UUID, session_id: UUID, document_id: UUID, provider: str, model: str
    ) -> Job:
        """Check the request and queue an analysis job; raises before anything is queued."""
        runner = self._require_runner()
        async with self._uow_factory() as uow:
            await uow.sessions.get(user_id=user_id, session_id=session_id)
            document = await uow.documents.get(user_id=user_id, document_id=document_id)
        if document.session_id != session_id:  # same answer as another user's document
            raise NotFoundError("the document is not in this session")
        plan = self._plan(user_id, document, provider, model, ANALYSIS_PROMPT_VARIANT)
        await self._require_saved_key(plan)
        return await runner.submit(
            user_id=user_id, session_id=session_id, kind="analysis",
            provider=plan.config.provider, model=plan.config.model,
            input_ids=(document.id,), document_ids=(document.id,),
            run=lambda: self._run_job(plan),
        )

    async def submit_retry(self, *, user_id: UUID, analysis_id: UUID) -> Job:
        """Queue a retry of a failed row with a retryable failure_kind (ADR-006 §4.10)."""
        runner = self._require_runner()
        async with self._uow_factory() as uow:
            row = await uow.analyses.get(user_id=user_id, analysis_id=analysis_id)
            document = await uow.documents.get(user_id=user_id, document_id=row.document_id)
        if row.status != "failed" or row.failure_kind not in RETRYABLE_FAILURE_KINDS:
            raise NotRetryableError()
        plan = self._plan(user_id, document, row.provider, row.model, row.prompt_variant)
        await self._require_saved_key(plan)
        return await runner.submit(
            user_id=user_id, session_id=row.session_id, kind="analysis",
            provider=plan.config.provider, model=plan.config.model,
            input_ids=(document.id,), document_ids=(document.id,), retry_of=row.analysis_id,
            run=lambda: self._run_job(plan, retry_of=row.analysis_id),
        )

    # --- run inline (ADR-004 §7.4): submit checks and execute without a runner ---

    async def run_analysis(
        self, *, user_id: UUID, document_id: UUID, provider: str, model: str
    ) -> AnalysisResult:
        """Analyse one of the user's documents inline and store the result, failed ones included.

        Test-only: the app submits jobs instead; this runs the same steps without a runner.
        """
        async with self._uow_factory() as uow:
            document = await uow.documents.get(user_id=user_id, document_id=document_id)
        plan = self._plan(user_id, document, provider, model, ANALYSIS_PROMPT_VARIANT)
        return await self._execute(plan)

    # --- read and delete ---

    async def get(self, *, user_id: UUID, analysis_id: UUID) -> AnalysisResult:
        """Return one of the user's results."""
        async with self._uow_factory() as uow:
            return await uow.analyses.get(user_id=user_id, analysis_id=analysis_id)

    async def list_for_document(self, *, user_id: UUID, document_id: UUID) -> list[AnalysisResult]:
        """List a document's results, newest first."""
        async with self._uow_factory() as uow:
            return await uow.analyses.list_for_document(user_id=user_id, document_id=document_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[AnalysisResult]:
        """List a session's results, newest first."""
        async with self._uow_factory() as uow:
            return await uow.analyses.list_for_session(user_id=user_id, session_id=session_id)

    async def delete(self, *, user_id: UUID, analysis_id: UUID) -> None:
        """Delete one result, unless a comparison, synthesis or retry job uses it (409)."""
        if self._runner is not None:
            await ensure_unused(
                self._runner.store, user_id=user_id,
                input_ids=(analysis_id,), retry_of=(analysis_id,),
            )
        async with self._uow_factory() as uow:
            await uow.analyses.delete(user_id=user_id, analysis_id=analysis_id)
            await uow.commit()

    # --- execute ---

    def _plan(
        self, user_id: UUID, document: Document, provider: str, model: str, prompt_variant: str
    ) -> _Plan:
        """Check provider and model against the registry (unknown or inactive raises) and fix the request."""
        handle = (self._registry or default_registry()).create(provider, model)
        config = LLMConfig(provider=provider, model=handle.model, prompt_variant=prompt_variant)
        return _Plan(user_id, document, config, handle.requires_api_key)

    async def _require_saved_key(self, plan: _Plan) -> None:
        """MissingApiKeyError unless a key is saved for a cloud provider (not decrypted here)."""
        if not plan.requires_api_key:
            return
        info = await self._apikeys.get_info(user_id=plan.user_id, provider=plan.config.provider)
        if info is None:
            raise MissingApiKeyError(f"no {plan.config.provider} API key is saved for this account")

    def _require_runner(self) -> JobRunner:
        """The job runner; submit cannot work without one."""
        if self._runner is None:
            raise RuntimeError("AnalysisService was created without a job runner")
        return self._runner

    async def _run_job(self, plan: _Plan, *, retry_of: UUID | None = None) -> RunOutcome:
        """The job's run: execute with the start-of-job checks; known failures become JobFailure."""
        try:
            result = await self._execute(plan, retry_of=retry_of, recheck=True)
        except Exception as exc:
            for cls, code, message in _JOB_FAILURES:
                if isinstance(exc, cls):
                    raise JobFailure(code, message) from None
            raise
        return RunOutcome(result_id=result.analysis_id, result_status=result.status)

    async def _execute(
        self, plan: _Plan, *, retry_of: UUID | None = None, recheck: bool = False
    ) -> AnalysisResult:
        """Read and check the text, decrypt the key, analyse, then add the row (or replace it on a retry)."""
        registry = self._registry or default_registry()
        user_id, config = plan.user_id, plan.config
        document = await self._recheck(plan, retry_of) if recheck else plan.document

        # --- 1. text and key; no transaction stays open ---
        text = await self._load_text(document)
        key = content_hash(text_sha256=document.text_sha256, provider=config.provider,
                           model=config.model, prompt_variant=config.prompt_variant)
        api_key: str | None = None
        if plan.requires_api_key:  # the key saved now, even if replaced since submit or the first run
            api_key = await self._apikeys.get_key(user_id=user_id, provider=config.provider)
            if not api_key:
                raise MissingApiKeyError(f"no {config.provider} API key is saved for this account")

        # --- 2. the LLM call, no transaction open ---
        created_at = self._clock()
        outcome = await analyze(
            text, config, api_key, registry=registry, shim=self._shim, retry=retry_of is not None
        )
        del api_key  # the plaintext key lives no longer than the call
        finished_at = self._clock()

        result = outcome_to_result(
            outcome, analysis_id=retry_of or self._new_id(), document=document,
            content_hash=key, created_at=created_at, finished_at=finished_at,
        )

        # --- 3. write: one short transaction ---
        if retry_of is not None:
            await self._write_retry(user_id, result)
        else:
            await self._write_new(user_id, result)
        return result

    async def _recheck(self, plan: _Plan, retry_of: UUID | None) -> Document:
        """At job start: the document, its session and a retried row may have gone since submit."""
        user_id, document = plan.user_id, plan.document
        async with self._uow_factory() as uow:
            try:
                current = await uow.documents.get(user_id=user_id, document_id=document.id)
            except NotFoundError:
                try:
                    await uow.sessions.get(user_id=user_id, session_id=document.session_id)
                except NotFoundError:
                    raise SessionGoneError("the session was deleted before the job started") from None
                raise DocumentGoneError("the document was deleted before the job started") from None
            if retry_of is not None:
                try:
                    await uow.analyses.get(user_id=user_id, analysis_id=retry_of)
                except NotFoundError:
                    raise ResultGoneError("the retried result was deleted before the job started") from None
        return current

    async def _write_new(self, user_id: UUID, result: AnalysisResult) -> None:
        """Add a new row and touch the session; DocumentGoneError if the document went meanwhile."""
        try:
            async with self._uow_factory() as uow:
                await uow.analyses.add(user_id=user_id, result=result)
                await uow.sessions.touch(user_id=user_id, session_id=result.session_id)
                await uow.commit()
        except (NotFoundError, ConflictError) as exc:
            log.warning(
                "analysis %s of document %s dropped: the document was deleted during the call (%s)",
                result.analysis_id, result.document_id, type(exc).__name__,
            )
            raise DocumentGoneError(
                "the document was deleted while it was being analysed"
            ) from exc

    async def _write_retry(self, user_id: UUID, result: AnalysisResult) -> None:
        """Overwrite the retried row in place; ResultGoneError if it went meanwhile."""
        try:
            async with self._uow_factory() as uow:
                await uow.analyses.replace(user_id=user_id, result=result)
                await uow.sessions.touch(user_id=user_id, session_id=result.session_id)
                await uow.commit()
        except NotFoundError as exc:
            log.warning("retry of analysis %s dropped: the row was deleted during the call",
                        result.analysis_id)
            raise ResultGoneError("the result was deleted while it was being retried") from exc

    async def _load_text(self, document: Document) -> str:
        """Read the document's cleaned text and check it against the hash recorded at upload."""
        try:
            raw = await asyncio.to_thread(self._storage.read_text, document.text_path)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            log.error("document %s: text file unreadable (%s)", document.id, type(exc).__name__)
            raise DocumentTextError("the document's text could not be read") from None
        text = clean_text(raw)
        if text_sha256(text) != document.text_sha256:
            log.error("document %s: text file does not match its upload hash", document.id)
            raise DocumentTextError("the document's stored text has changed since upload")
        return text


__all__ = [
    "ANALYSIS_PROMPT_VARIANT",
    "AnalysisOutcome",
    "AnalysisService",
    "AnalysisStatus",
    "DocumentGoneError",
    "DocumentTextError",
    "MissingApiKeyError",
    "ResultGoneError",
    "SessionGoneError",
    "analyze",
    "default_registry",
    "outcome_to_result",
]
