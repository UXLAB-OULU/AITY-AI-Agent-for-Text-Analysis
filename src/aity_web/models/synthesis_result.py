"""Domain model of the persisted record of one synthesis of 2-5 analysis results (ADR-010 §4.7)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from aity_web.llm.types import ProviderName, TokenUsage
from aity_web.models._result_rules import FailureKind, ResultStatus, check_result_row
from aity_web.models._types import DOMAIN_CONFIG, Name, UtcDatetime
from aity_web.models.llm_config import LLMConfig
from aity_web.models.sustainability import SustainabilitySum
from aity_web.models.synthesis_payload import LLMSynthesisPayload

SYNTHESIS_RESULT_SCHEMA_VERSION = 1
SYNTHESIS_INPUTS_MIN, SYNTHESIS_INPUTS_MAX = 2, 5


class SynthesisResult(BaseModel):
    """The stored record of one synthesis: links to its input analyses, the LLM payload,
    provenance, usage, the summed sustainability figures and audit fields.

    Keeps no copy of its inputs; it is deleted with any of them.
    """

    model_config = DOMAIN_CONFIG

    schema_version: Literal[1] = SYNTHESIS_RESULT_SCHEMA_VERSION

    # Identity
    synthesis_id: UUID
    session_id: UUID
    user_id: UUID

    # Inputs in label order: the first is "1", the last "n"
    analysis_ids: tuple[UUID, ...] = Field(
        min_length=SYNTHESIS_INPUTS_MIN, max_length=SYNTHESIS_INPUTS_MAX
    )

    # Provenance of the synthesis call
    provider: ProviderName
    model: Name
    prompt_variant: Name

    payload: LLMSynthesisPayload | None = None
    token_usage: TokenUsage | None = None  # None only when the call failed
    sustainability: SustainabilitySum  # computed from the inputs, not the call

    # Audit
    status: ResultStatus
    error: str | None = None
    failure_kind: FailureKind | None = None  # failed rows only
    created_at: UtcDatetime
    finished_at: UtcDatetime

    @model_validator(mode="after")
    def _check_consistency(self) -> SynthesisResult:
        """Enforce the shared row rules and distinct inputs."""
        if len(set(self.analysis_ids)) != len(self.analysis_ids):
            raise ValueError("analysis_ids must be distinct")
        check_result_row(
            status=self.status, payload=self.payload, token_usage=self.token_usage,
            error=self.error, failure_kind=self.failure_kind,
            created_at=self.created_at, finished_at=self.finished_at,
        )
        return self

    @property
    def config(self) -> LLMConfig:
        """The LLMConfig of the synthesis call."""
        return LLMConfig(
            provider=self.provider, model=self.model, prompt_variant=self.prompt_variant
        )
