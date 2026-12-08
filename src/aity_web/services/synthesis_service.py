"""Synthesis service: 2-5 ok analyses of one session, one per document, combined by an LLM
(ADR-010).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from aity_web.models.sustainability import SustainabilitySum
from aity_web.models.synthesis_payload import (
    LLMSynthesisPayload,
    llm_synthesis_payload_schema,
    normalize_synthesis_payload,
    synthesis_payload_issues,
)
from aity_web.models.synthesis_result import (
    SYNTHESIS_INPUTS_MAX,
    SYNTHESIS_INPUTS_MIN,
    SynthesisResult,
)
from aity_web.repositories.base import UnitOfWork
from aity_web.services._inputs import (
    DuplicateDocumentInputError,
    Input,
    InputNotOkError,
    require_one_per_document,
    synthesis_block,
    synthesis_figures,
    synthesis_labels,
)
from aity_web.services._llm_call import CallResult
from aity_web.services._multi_input import MultiInputService, Plan, Shown
from aity_web.services.jobs import Job

SYNTHESIS_PROMPT_VARIANT = "default_synthesis"
"""Prompt variant used for syntheses, set by the operator."""


class SynthesisService(MultiInputService[SynthesisResult, LLMSynthesisPayload]):
    """Submits, runs, retries, shows and deletes syntheses of 2-5 analyses."""

    kind = "synthesis"
    prompt_variant = SYNTHESIS_PROMPT_VARIANT
    payload_model = LLMSynthesisPayload

    async def submit_synthesis(
        self, *, user_id: UUID, session_id: UUID, analysis_ids: Sequence[UUID],
        provider: str, model: str,
    ) -> Job:
        """Check the request and queue a synthesis job; the order gives the labels 1 to n."""
        if not SYNTHESIS_INPUTS_MIN <= len(analysis_ids) <= SYNTHESIS_INPUTS_MAX:
            raise ValueError(
                f"a synthesis takes {SYNTHESIS_INPUTS_MIN} to {SYNTHESIS_INPUTS_MAX} analyses"
            )
        return await self._submit(
            user_id=user_id, session_id=session_id, analysis_ids=analysis_ids,
            provider=provider, model=model,
        )

    async def submit_retry(self, *, user_id: UUID, synthesis_id: UUID) -> Job:
        """Queue a retry of a failed synthesis whose output was broken or cut off."""
        return await self._submit_retry(user_id=user_id, row_id=synthesis_id)

    async def get(self, *, user_id: UUID, synthesis_id: UUID) -> SynthesisResult:
        """Return one of the user's syntheses.

        Test-only: the routes use show(), which adds the inputs.
        """
        return await self._get(user_id=user_id, row_id=synthesis_id)

    async def show(self, *, user_id: UUID, synthesis_id: UUID) -> Shown[SynthesisResult]:
        """One of the user's syntheses with its inputs read live."""
        return await self._show(user_id=user_id, row_id=synthesis_id)

    async def delete(self, *, user_id: UUID, synthesis_id: UUID) -> None:
        """Delete one synthesis, unless a retry of it waits or runs (409)."""
        await self._delete(user_id=user_id, row_id=synthesis_id)

    # --- hooks ---

    def _labels(self, n: int) -> tuple[str, ...]:
        """"1" to "n"."""
        return synthesis_labels(n)

    def _check_inputs(self, inputs: Sequence[Input]) -> None:
        """At most one input per document."""
        require_one_per_document(inputs)

    def _repo(self, uow: UnitOfWork) -> Any:
        """The syntheses repository."""
        return uow.syntheses

    def _row_id(self, row: SynthesisResult) -> UUID:
        """The synthesis id."""
        return row.synthesis_id

    def _row_inputs(self, row: SynthesisResult) -> tuple[UUID, ...]:
        """The inputs in label order."""
        return row.analysis_ids

    def _block(self, inputs: Sequence[Input]) -> str:
        """The results labelled 1 to n."""
        return synthesis_block(inputs)

    def _figures(self, inputs: Sequence[Input]) -> SustainabilitySum:
        """The summed energy and CO2e."""
        return synthesis_figures(inputs)

    def _schema(self) -> dict[str, Any]:
        """The synthesis schema."""
        return llm_synthesis_payload_schema()

    def _normalize(self, payload: LLMSynthesisPayload) -> LLMSynthesisPayload:
        """Normalised lists and text."""
        return normalize_synthesis_payload(payload)

    def _issues(self, payload: LLMSynthesisPayload) -> list[str]:
        """Synthesis issues."""
        return synthesis_payload_issues(payload)

    def _build(
        self, *, row_id: UUID, plan: Plan, call: CallResult[LLMSynthesisPayload],
        sustainability: Any, created_at: datetime, finished_at: datetime,
    ) -> SynthesisResult:
        """The synthesis row."""
        return SynthesisResult(
            synthesis_id=row_id, session_id=plan.session_id, user_id=plan.user_id,
            analysis_ids=plan.analysis_ids,
            provider=plan.config.provider, model=plan.config.model,
            prompt_variant=plan.config.prompt_variant,
            payload=call.payload, token_usage=call.token_usage, sustainability=sustainability,
            status=call.status, error=call.stored_error, failure_kind=call.failure_kind,
            created_at=created_at, finished_at=finished_at,
        )


__all__ = [
    "SYNTHESIS_PROMPT_VARIANT",
    "DuplicateDocumentInputError",
    "InputNotOkError",
    "SynthesisService",
]
