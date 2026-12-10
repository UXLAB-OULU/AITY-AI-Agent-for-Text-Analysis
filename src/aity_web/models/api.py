"""Request and response bodies for the API: errors, health, accounts, keys, sessions, documents,
providers, analyses, comparisons, syntheses and jobs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aity_web.llm.types import ProviderName, TokenUsage
from aity_web.models._result_rules import FailureKind
from aity_web.models._types import Name
from aity_web.models.analysis_payload import LLMAnalysisPayload, Topic
from aity_web.models.analysis_result import AnalysisResult, AnalysisStatus
from aity_web.models.comparison_payload import LLMComparisonPayload
from aity_web.models.comparison_result import ComparisonResult
from aity_web.models.document import Document, SourceType
from aity_web.models.session import Session, SessionDescription, SessionName
from aity_web.models.user import User
from aity_web.models.user_api_key import CloudProviderName
from aity_web.models.sustainability import (
    EstimateStatus,
    EstimationSource,
    SustainabilityComparison,
    SustainabilityMetrics,
    SustainabilitySum,
)
from aity_web.models.synthesis_payload import LLMSynthesisPayload
from aity_web.models.synthesis_result import (
    SYNTHESIS_INPUTS_MAX,
    SYNTHESIS_INPUTS_MIN,
    SynthesisResult,
)

_REQUEST = ConfigDict(extra="forbid", frozen=True)
_RESPONSE = ConfigDict(extra="forbid", frozen=True)


# --- errors and health ---


class ErrorDetail(BaseModel):
    """Machine-readable code and a short, user-safe message; job_ids only on 409 has_queued_jobs."""

    model_config = _RESPONSE

    code: str
    message: str
    job_ids: list[UUID] | None = None


class ErrorOut(BaseModel):
    """The single error body of every route: {"error": {"code", "message"}}."""

    model_config = _RESPONSE

    error: ErrorDetail


class HealthOut(BaseModel):
    """Liveness answer."""

    model_config = _RESPONSE

    status: Literal["ok"]


CheckStatus = Literal["ok", "fail", "skipped"]
"""Result of one readiness check; "skipped" = could not or need not run, never a failure."""


class ReadinessChecksOut(BaseModel):
    """One result per readiness check; no error text."""

    model_config = _RESPONSE

    database: CheckStatus
    ollama: CheckStatus
    pinned_model: CheckStatus
    uploads_dir: CheckStatus


class ReadyOut(BaseModel):
    """Readiness answer: "ready" (200) unless a check failed ("not_ready", 503)."""

    model_config = _RESPONSE

    status: Literal["ready", "not_ready"]
    checks: ReadinessChecksOut


# --- accounts ---


class AccountIn(BaseModel):
    """Register or log in; the account rules are checked by the service, not here.

    invite_code is read by register only (when the server requires one); login ignores it.
    """

    model_config = _REQUEST

    # generous bounds only cap the body size; 8-100 and 1-64 are AuthService's rules
    username: str = Field(max_length=256)
    password: str = Field(max_length=1024, repr=False)
    invite_code: str | None = Field(default=None, max_length=256, repr=False)


class UserOut(BaseModel):
    """The logged-in user as the API returns it (never the password hash)."""

    model_config = _RESPONSE

    id: UUID
    username: str
    created_at: datetime

    @classmethod
    def from_domain(cls, user: User) -> UserOut:
        """Build the response from a user."""
        return cls(id=user.id, username=user.username, created_at=user.created_at)


# --- API keys ---


class ApiKeyIn(BaseModel):
    """Store or replace the key for a provider; provider and key are checked by the service."""

    model_config = _REQUEST

    provider: str = Field(max_length=32)
    api_key: str = Field(max_length=4096, repr=False)


class ApiKeyOut(BaseModel):
    """A stored key as the API returns it: provider, mask and timestamps, never the key."""

    model_config = ConfigDict(extra="forbid", frozen=True, from_attributes=True)

    provider: CloudProviderName
    mask: str
    created_at: datetime
    updated_at: datetime


class ApiKeyCheckOut(BaseModel):
    """The provider accepted the stored key."""

    model_config = _RESPONSE

    provider: CloudProviderName
    valid: Literal[True] = True


# --- sessions ---


class SessionCreate(BaseModel):
    """Request body to create a session."""

    model_config = _REQUEST

    name: SessionName
    description: SessionDescription = None


class SessionUpdate(BaseModel):
    """PATCH body: omitted fields stay unchanged and a null description clears it."""

    model_config = _REQUEST

    name: SessionName | None = None
    description: SessionDescription = None

    @model_validator(mode="after")
    def _name_not_null(self) -> SessionUpdate:
        """Reject an explicit null name."""
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self

    def changes(self) -> dict[str, Any]:
        """Return only the fields the client sent."""
        return {name: getattr(self, name) for name in self.model_fields_set}


class SessionOut(BaseModel):
    """A session as the API returns it, with its document count."""

    model_config = _RESPONSE

    id: UUID
    name: str
    description: str | None
    document_count: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, session: Session, *, document_count: int) -> SessionOut:
        """Build the response from a session and its document count."""
        return cls(
            id=session.id, name=session.name, description=session.description,
            document_count=document_count,
            created_at=session.created_at, updated_at=session.updated_at,
        )


# --- documents ---


class DocumentOut(BaseModel):
    """A document as the API returns it (no paths or hashes)."""

    model_config = _RESPONSE

    id: UUID
    session_id: UUID
    original_filename: str
    source_type: SourceType
    char_count: int
    word_count: int | None          # None for documents uploaded before W6
    uploaded_at: datetime

    @classmethod
    def from_domain(cls, document: Document) -> DocumentOut:
        """Build the response from a document."""
        return cls(
            id=document.id, session_id=document.session_id,
            original_filename=document.original_filename, source_type=document.source_type,
            char_count=document.char_count, word_count=document.word_count,
            uploaded_at=document.uploaded_at,
        )


# --- providers ---


class ModelOut(BaseModel):
    """A model the user may pick for a new analysis, with its input limits (ADR-007).

    max_input_words is the document word cap (AITY Built-in only); max_input_chars the
    characters of document text the token budget allows. None means no limit of that kind.
    A longer document is cut at submit; the UI compares them with DocumentOut.word_count
    and char_count to warn first.
    """

    model_config = _RESPONSE

    id: str
    display_name: str
    tier: str
    default: bool
    context_window: int | None
    max_input_words: int | None
    max_input_chars: int | None
    latency_hint: str


class ProviderOut(BaseModel):
    """A provider with the models it offers now; requires_api_key marks the BYOK providers."""

    model_config = _RESPONSE

    name: ProviderName
    display_name: str
    requires_api_key: bool
    models: list[ModelOut]


# --- analyses ---


class AnalysisCreate(BaseModel):
    """Request body to start an analysis: a document of the path's session, provider and model."""

    model_config = _REQUEST

    document_id: UUID
    provider: ProviderName
    model: Name


class SustainabilityOut(BaseModel):
    """Sustainability metrics as the API returns them, without server-side warnings."""

    model_config = _RESPONSE

    energy_kwh: float | None
    co2e_kg: float | None
    estimate_status: EstimateStatus
    estimation_source: EstimationSource | None
    latency_seconds: float
    errors: list[str]

    @classmethod
    def from_domain(cls, metrics: SustainabilityMetrics) -> SustainabilityOut:
        """Build the response from the stored metrics."""
        return cls(**metrics.model_dump(exclude={"warnings"}))


class AnalysisResultOut(BaseModel):
    """An analysis as the API returns it."""

    model_config = _RESPONSE

    analysis_id: UUID
    session_id: UUID
    document_id: UUID
    provider: ProviderName
    model: str
    prompt_variant: str
    status: AnalysisStatus
    error: str | None
    failure_kind: FailureKind | None
    payload: LLMAnalysisPayload | None
    token_usage: TokenUsage | None
    sustainability: SustainabilityOut
    used_words: int | None
    truncated: bool
    truncation_warning: str | None
    created_at: datetime
    finished_at: datetime

    @classmethod
    def from_domain(cls, result: AnalysisResult) -> AnalysisResultOut:
        """Build the response from a stored result."""
        return cls(
            analysis_id=result.analysis_id, session_id=result.session_id,
            document_id=result.document_id, provider=result.provider, model=result.model,
            prompt_variant=result.prompt_variant, status=result.status, error=result.error,
            failure_kind=result.failure_kind, payload=result.payload, token_usage=result.token_usage,
            sustainability=SustainabilityOut.from_domain(result.sustainability),
            used_words=result.used_words, truncated=result.truncated,
            truncation_warning=result.truncation_warning,
            created_at=result.created_at, finished_at=result.finished_at,
        )


# --- comparisons and syntheses (ADR-010 §4.1, §4.10) ---


def _distinct(ids: list[UUID]) -> list[UUID]:
    """Reject repeated input ids."""
    if len(set(ids)) != len(ids):
        raise ValueError("the analysis ids must be distinct")
    return ids


class ComparisonCreate(BaseModel):
    """Request body to start a comparison: two distinct ok analyses of the path's session (the
    first is Result A), provider and model.
    """

    model_config = _REQUEST

    analysis_ids: list[UUID] = Field(min_length=2, max_length=2)
    provider: ProviderName
    model: Name

    _check_ids = field_validator("analysis_ids")(_distinct)


class SynthesisCreate(BaseModel):
    """Request body to start a synthesis: 2-5 distinct ok analyses of the path's session, one
    per document (the order gives the labels 1 to n), provider and model.
    """

    model_config = _REQUEST

    analysis_ids: list[UUID] = Field(min_length=SYNTHESIS_INPUTS_MIN, max_length=SYNTHESIS_INPUTS_MAX)
    provider: ProviderName
    model: Name

    _check_ids = field_validator("analysis_ids")(_distinct)


class ResultInputOut(BaseModel):
    """One input of a comparison or synthesis, read live from the input analysis and its document.

    missing is true only when a raw database delete left a synthesis link behind; the other
    fields are then empty.
    """

    model_config = _RESPONSE

    label: str
    analysis_id: UUID
    missing: bool
    document_id: UUID | None
    document_name: str | None
    provider: ProviderName | None
    model: str | None
    summary: str | None
    keywords: list[str]
    topics: list[Topic]
    energy_kwh: float | None
    co2e_kg: float | None
    estimation_source: EstimationSource | None
    no_estimate: bool

    @classmethod
    def from_domain(
        cls, label: str, analysis_id: UUID,
        analysis: AnalysisResult | None, document: Document | None,
    ) -> ResultInputOut:
        """Build the input from its analysis and document, or a missing one."""
        if analysis is None or document is None:
            return cls(
                label=label, analysis_id=analysis_id, missing=True, document_id=None,
                document_name=None, provider=None, model=None, summary=None, keywords=[],
                topics=[], energy_kwh=None, co2e_kg=None, estimation_source=None, no_estimate=True,
            )
        metrics, payload = analysis.sustainability, analysis.payload
        return cls(
            label=label, analysis_id=analysis_id, missing=False, document_id=document.id,
            document_name=document.original_filename, provider=analysis.provider,
            model=analysis.model, summary=payload.summary if payload else None,
            keywords=list(payload.keywords) if payload else [],
            topics=list(payload.topics) if payload else [],
            energy_kwh=metrics.energy_kwh, co2e_kg=metrics.co2e_kg,
            estimation_source=metrics.estimation_source,
            no_estimate=metrics.estimate_status == "unavailable",
        )


class ComparisonOut(BaseModel):
    """A comparison as the API returns it, with its two inputs (A, B) read live."""

    model_config = _RESPONSE

    comparison_id: UUID
    session_id: UUID
    provider: ProviderName
    model: str
    prompt_variant: str
    status: AnalysisStatus
    error: str | None
    failure_kind: FailureKind | None
    payload: LLMComparisonPayload | None
    inputs: list[ResultInputOut]
    same_document: bool
    sustainability: SustainabilityComparison
    token_usage: TokenUsage | None
    created_at: datetime
    finished_at: datetime

    @classmethod
    def from_domain(cls, result: ComparisonResult, inputs: list[ResultInputOut]) -> ComparisonOut:
        """Build the response from a stored comparison and its inputs."""
        docs = {i.document_id for i in inputs}
        return cls(
            comparison_id=result.comparison_id, session_id=result.session_id,
            provider=result.provider, model=result.model, prompt_variant=result.prompt_variant,
            status=result.status, error=result.error, failure_kind=result.failure_kind,
            payload=result.payload, inputs=inputs,
            same_document=len(docs) == 1 and None not in docs,
            sustainability=result.sustainability, token_usage=result.token_usage,
            created_at=result.created_at, finished_at=result.finished_at,
        )


class SynthesisOut(BaseModel):
    """A synthesis as the API returns it, with its inputs (1 to n) read live."""

    model_config = _RESPONSE

    synthesis_id: UUID
    session_id: UUID
    provider: ProviderName
    model: str
    prompt_variant: str
    status: AnalysisStatus
    error: str | None
    failure_kind: FailureKind | None
    payload: LLMSynthesisPayload | None
    inputs: list[ResultInputOut]
    sustainability: SustainabilitySum
    token_usage: TokenUsage | None
    created_at: datetime
    finished_at: datetime

    @classmethod
    def from_domain(cls, result: SynthesisResult, inputs: list[ResultInputOut]) -> SynthesisOut:
        """Build the response from a stored synthesis and its inputs."""
        return cls(
            synthesis_id=result.synthesis_id, session_id=result.session_id,
            provider=result.provider, model=result.model, prompt_variant=result.prompt_variant,
            status=result.status, error=result.error, failure_kind=result.failure_kind,
            payload=result.payload, inputs=inputs, sustainability=result.sustainability,
            token_usage=result.token_usage, created_at=result.created_at,
            finished_at=result.finished_at,
        )


# --- jobs (ADR-006) ---

JobKindOut = Literal["analysis", "comparison", "synthesis"]
JobStatusOut = Literal["queued", "running", "finished", "failed"]


class JobErrorOut(BaseModel):
    """Why a job ended without a result row."""

    model_config = _RESPONSE

    code: str
    message: str


class JobOut(BaseModel):
    """A job as the API returns it; the result itself is read from the action's own route."""

    model_config = _RESPONSE

    id: UUID
    kind: JobKindOut
    session_id: UUID
    provider: ProviderName
    model: str
    input_ids: list[UUID]
    retry_of: UUID | None
    status: JobStatusOut
    queue_position: int | None
    result_id: UUID | None
    result_status: AnalysisStatus | None
    error: JobErrorOut | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


__all__ = [
    "AccountIn",
    "AnalysisCreate",
    "AnalysisResultOut",
    "ApiKeyCheckOut",
    "ApiKeyIn",
    "ApiKeyOut",
    "ComparisonCreate",
    "ComparisonOut",
    "DocumentOut",
    "ErrorDetail",
    "ErrorOut",
    "HealthOut",
    "JobErrorOut",
    "JobKindOut",
    "JobOut",
    "JobStatusOut",
    "ModelOut",
    "ProviderOut",
    "ResultInputOut",
    "SessionCreate",
    "SessionOut",
    "SessionUpdate",
    "SustainabilityOut",
    "SynthesisCreate",
    "SynthesisOut",
    "UserOut",
]
