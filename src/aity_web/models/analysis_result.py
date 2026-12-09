"""Domain model of the persisted record of one analysis."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from aity_web.llm.types import ProviderName, TokenUsage
from aity_web.models._result_rules import FailureKind, ResultStatus, check_result_row
from aity_web.models._types import DOMAIN_CONFIG, Name, Sha256Hex, UtcDatetime
from aity_web.models.analysis_payload import LLMAnalysisPayload
from aity_web.models.llm_config import LLMConfig
from aity_web.models.sustainability import SustainabilityMetrics

ANALYSIS_RESULT_SCHEMA_VERSION = 1

AnalysisStatus = ResultStatus


class AnalysisResult(BaseModel):
    """The stored record of one analysis: the LLM payload plus provenance, usage, sustainability and
    audit fields.
    """
    model_config = DOMAIN_CONFIG

    # Bumped on any breaking change to the persisted shape; a row with an
    # unknown version is refused, never coerced.
    schema_version: Literal[1] = ANALYSIS_RESULT_SCHEMA_VERSION

    # Identity
    analysis_id: UUID
    session_id: UUID
    document_id: UUID
    user_id: UUID

    # Provenance - what produced this result
    provider: ProviderName
    model: Name
    prompt_variant: Name

    # from analysis result
    payload: LLMAnalysisPayload | None = None

    # Cost and impact 
    token_usage: TokenUsage | None = None # None only when the call failed 
    sustainability: SustainabilityMetrics

    # Cache key - derived from the inputs; stored but not looked up in v1 (no analysis cache)
    content_hash: Sha256Hex
    cache_key_version: int = Field(ge=1)

    # Input handling (ADR-007): words sent to the model (None on rows from before W6);
    # truncated when fewer than the document's words were sent, with the warning text
    used_words: int | None = Field(default=None, ge=1)
    truncated: bool = False
    truncation_warning: str | None = None

    # Audit
    status: AnalysisStatus
    error: str | None = None
    failure_kind: FailureKind | None = None  # failed rows only; decides retry (ADR-006 §4.10)
    created_at: UtcDatetime
    finished_at: UtcDatetime

    @model_validator(mode="after")
    def _check_consistency(self) -> AnalysisResult:
        """Enforce the status, payload, error, failure kind, truncation and timestamp rules of a row."""
        check_result_row(
            status=self.status, payload=self.payload, token_usage=self.token_usage,
            error=self.error, failure_kind=self.failure_kind,
            created_at=self.created_at, finished_at=self.finished_at,
        )
        if self.truncated != (self.truncation_warning is not None):
            raise ValueError("truncation_warning is set iff truncated")
        if self.truncated and self.used_words is None:
            raise ValueError("a truncated row records used_words")
        return self

    @property
    def config(self) -> LLMConfig:
        """The LLMConfig that produced this row."""
        return LLMConfig(
            provider=self.provider, model=self.model, prompt_variant=self.prompt_variant
        )
