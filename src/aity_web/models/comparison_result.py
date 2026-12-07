"""Domain model of the persisted record of one comparison of two analysis results (ADR-010 §4.7)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, model_validator

from aity_web.llm.types import ProviderName, TokenUsage
from aity_web.models._result_rules import FailureKind, ResultStatus, check_result_row
from aity_web.models._types import DOMAIN_CONFIG, Name, UtcDatetime
from aity_web.models.comparison_payload import LLMComparisonPayload
from aity_web.models.llm_config import LLMConfig
from aity_web.models.sustainability import SustainabilityComparison

COMPARISON_RESULT_SCHEMA_VERSION = 1


class ComparisonResult(BaseModel):
    """The stored record of one comparison: links to its two input analyses, the LLM payload,
    provenance, usage, the computed sustainability verdict and audit fields.

    Keeps no copy of its inputs; it is deleted with either of them.
    """

    model_config = DOMAIN_CONFIG

    schema_version: Literal[1] = COMPARISON_RESULT_SCHEMA_VERSION

    # Identity
    comparison_id: UUID
    session_id: UUID
    user_id: UUID

    # Inputs: the first is "Result A", the second "Result B"
    analysis_a_id: UUID
    analysis_b_id: UUID

    # Provenance of the comparison call
    provider: ProviderName
    model: Name
    prompt_variant: Name

    payload: LLMComparisonPayload | None = None
    token_usage: TokenUsage | None = None  # None only when the call failed
    sustainability: SustainabilityComparison  # computed from the inputs, not the call

    # Audit
    status: ResultStatus
    error: str | None = None
    failure_kind: FailureKind | None = None  # failed rows only
    created_at: UtcDatetime
    finished_at: UtcDatetime

    @model_validator(mode="after")
    def _check_consistency(self) -> ComparisonResult:
        """Enforce the shared row rules and two different inputs."""
        if self.analysis_a_id == self.analysis_b_id:
            raise ValueError("analysis_a_id and analysis_b_id must differ")
        check_result_row(
            status=self.status, payload=self.payload, token_usage=self.token_usage,
            error=self.error, failure_kind=self.failure_kind,
            created_at=self.created_at, finished_at=self.finished_at,
        )
        return self

    @property
    def analysis_ids(self) -> tuple[UUID, UUID]:
        """The two input analysis ids in label order (A, B)."""
        return (self.analysis_a_id, self.analysis_b_id)

    @property
    def config(self) -> LLMConfig:
        """The LLMConfig of the comparison call."""
        return LLMConfig(
            provider=self.provider, model=self.model, prompt_variant=self.prompt_variant
        )
