"""Comparison service: two ok analyses of one session compared by an LLM (ADR-010)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from aity_web.models.comparison_payload import (
    LLMComparisonPayload,
    comparison_payload_issues,
    llm_comparison_payload_schema,
    normalize_comparison_payload,
)
from aity_web.models.comparison_result import ComparisonResult
from aity_web.models.sustainability import SustainabilityComparison
from aity_web.repositories.base import UnitOfWork
from aity_web.services._inputs import (
    COMPARISON_LABELS,
    Input,
    InputNotOkError,
    comparison_block,
    comparison_figures,
)
from aity_web.services._llm_call import CallResult
from aity_web.services._multi_input import MultiInputService, Plan, Shown
from aity_web.services.jobs import Job

COMPARISON_PROMPT_VARIANT = "default_comparison"
"""Prompt variant used for comparisons, set by the operator."""


class ComparisonService(MultiInputService[ComparisonResult, LLMComparisonPayload]):
    """Submits, runs, retries, shows and deletes comparisons of two analyses."""

    kind = "comparison"
    prompt_variant = COMPARISON_PROMPT_VARIANT
    payload_model = LLMComparisonPayload

    async def submit_comparison(
        self, *, user_id: UUID, session_id: UUID, analysis_ids: Sequence[UUID],
        provider: str, model: str,
    ) -> Job:
        """Check the request and queue a comparison job; the first id is Result A."""
        if len(analysis_ids) != 2:
            raise ValueError("a comparison takes exactly two analyses")
        return await self._submit(
            user_id=user_id, session_id=session_id, analysis_ids=analysis_ids,
            provider=provider, model=model,
        )

    async def submit_retry(self, *, user_id: UUID, comparison_id: UUID) -> Job:
        """Queue a retry of a failed comparison whose output was broken or cut off."""
        return await self._submit_retry(user_id=user_id, row_id=comparison_id)

    async def get(self, *, user_id: UUID, comparison_id: UUID) -> ComparisonResult:
        """Return one of the user's comparisons.

        Test-only: the routes use show(), which adds the inputs.
        """
        return await self._get(user_id=user_id, row_id=comparison_id)

    async def show(self, *, user_id: UUID, comparison_id: UUID) -> Shown[ComparisonResult]:
        """One of the user's comparisons with its two inputs read live."""
        return await self._show(user_id=user_id, row_id=comparison_id)

    async def delete(self, *, user_id: UUID, comparison_id: UUID) -> None:
        """Delete one comparison, unless a retry of it waits or runs (409)."""
        await self._delete(user_id=user_id, row_id=comparison_id)

    # --- hooks ---

    def _labels(self, n: int) -> tuple[str, ...]:
        """"A" and "B"."""
        return COMPARISON_LABELS[:n]

    def _repo(self, uow: UnitOfWork) -> Any:
        """The comparisons repository."""
        return uow.comparisons

    def _row_id(self, row: ComparisonResult) -> UUID:
        """The comparison id."""
        return row.comparison_id

    def _row_inputs(self, row: ComparisonResult) -> tuple[UUID, ...]:
        """Result A and Result B."""
        return row.analysis_ids

    def _block(self, inputs: Sequence[Input]) -> str:
        """same_document and the two results."""
        return comparison_block(inputs)

    def _figures(self, inputs: Sequence[Input]) -> SustainabilityComparison:
        """The energy and CO2e verdicts."""
        return comparison_figures(inputs)

    def _schema(self) -> dict[str, Any]:
        """The comparison schema."""
        return llm_comparison_payload_schema()

    def _normalize(self, payload: LLMComparisonPayload) -> LLMComparisonPayload:
        """Normalised lists and text."""
        return normalize_comparison_payload(payload)

    def _issues(self, payload: LLMComparisonPayload) -> list[str]:
        """Comparison issues."""
        return comparison_payload_issues(payload)

    def _build(
        self, *, row_id: UUID, plan: Plan, call: CallResult[LLMComparisonPayload],
        sustainability: Any, created_at: datetime, finished_at: datetime,
    ) -> ComparisonResult:
        """The comparison row."""
        a, b = plan.analysis_ids
        return ComparisonResult(
            comparison_id=row_id, session_id=plan.session_id, user_id=plan.user_id,
            analysis_a_id=a, analysis_b_id=b,
            provider=plan.config.provider, model=plan.config.model,
            prompt_variant=plan.config.prompt_variant,
            payload=call.payload, token_usage=call.token_usage, sustainability=sustainability,
            status=call.status, error=call.stored_error, failure_kind=call.failure_kind,
            created_at=created_at, finished_at=finished_at,
        )


__all__ = ["COMPARISON_PROMPT_VARIANT", "ComparisonService", "InputNotOkError"]
