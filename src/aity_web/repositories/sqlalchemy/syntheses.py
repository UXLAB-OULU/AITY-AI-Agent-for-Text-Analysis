"""PostgreSQL implementation of the synthesis repository (ADR-010).

A synthesis is one syntheses row plus one synthesis_inputs row per input, in label
order (position 0 is label "1").
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update

from aity_web.db.tables import syntheses, synthesis_inputs
from aity_web.models import SynthesisResult
from aity_web.repositories._identity import SYNTHESIS_IDENTITY, check_same_identity
from aity_web.repositories.base import NotFoundError, SynthesisRepository
from aity_web.repositories.sqlalchemy._common import SqlRepo, dump_row
from aity_web.repositories.sqlalchemy.comparisons import check_inputs, require_session


def to_row(result: SynthesisResult) -> dict[str, Any]:
    """Convert a synthesis to syntheses column values (the inputs go to synthesis_inputs)."""
    return dump_row(result, exclude={"analysis_ids"})


def from_row(row: Any, analysis_ids: list[UUID]) -> SynthesisResult:
    """Build a synthesis from its row and its input ids in label order."""
    return SynthesisResult.model_validate({**row._mapping, "analysis_ids": analysis_ids})


class SqlAlchemySynthesisRepository(SqlRepo, SynthesisRepository):
    """SQLAlchemy implementation of SynthesisRepository."""

    async def _inputs(self, synthesis_ids: list[UUID]) -> dict[UUID, list[UUID]]:
        """Load the input ids of several syntheses in one query, each in label order."""
        if not synthesis_ids:
            return {}
        rows = await self._execute(
            select(synthesis_inputs.c.synthesis_id, synthesis_inputs.c.analysis_id)
            .where(synthesis_inputs.c.synthesis_id.in_(synthesis_ids))
            .order_by(synthesis_inputs.c.synthesis_id, synthesis_inputs.c.position)
        )
        inputs: dict[UUID, list[UUID]] = defaultdict(list)
        for synthesis_id, analysis_id in rows:
            inputs[synthesis_id].append(analysis_id)
        return inputs

    async def _owned(self, user_id: UUID, synthesis_id: UUID) -> SynthesisResult:
        """Return the user's synthesis or raise NotFoundError."""
        row = (
            await self._execute(
                select(syntheses).where(
                    syntheses.c.synthesis_id == synthesis_id, syntheses.c.user_id == user_id
                )
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError(f"synthesis {synthesis_id} not found")
        return from_row(row, (await self._inputs([synthesis_id]))[synthesis_id])

    async def add(self, *, user_id: UUID, result: SynthesisResult) -> SynthesisResult:
        """Insert a result built by the service, with its inputs in label order."""
        if result.user_id != user_id:
            raise ValueError("result.user_id does not match user_id")
        await check_inputs(self, user_id, result.session_id, result.analysis_ids)
        conflict = f"synthesis id {result.synthesis_id} already exists, or an input is gone"
        await self._insert(insert(syntheses).values(**to_row(result)), conflict)
        await self._insert(
            insert(synthesis_inputs).values([
                {"synthesis_id": result.synthesis_id, "position": i, "analysis_id": aid}
                for i, aid in enumerate(result.analysis_ids)
            ]),
            conflict,
        )
        return result

    async def replace(self, *, user_id: UUID, result: SynthesisResult) -> SynthesisResult:
        """Overwrite a stored result in place; identity fields and inputs may not change."""
        stored = await self._owned(user_id, result.synthesis_id)
        check_same_identity(stored, result, SYNTHESIS_IDENTITY)
        await self._execute(
            update(syntheses)
            .where(syntheses.c.synthesis_id == result.synthesis_id, syntheses.c.user_id == user_id)
            .values(**to_row(result))
        )
        return result

    async def get(self, *, user_id: UUID, synthesis_id: UUID) -> SynthesisResult:
        """Return one of the user's syntheses."""
        return await self._owned(user_id, synthesis_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[SynthesisResult]:
        """List a session's syntheses, newest first."""
        await require_session(self, user_id, session_id)
        rows = list(
            await self._execute(
                select(syntheses)
                .where(syntheses.c.session_id == session_id, syntheses.c.user_id == user_id)
                .order_by(syntheses.c.created_at.desc(), syntheses.c.synthesis_id)
            )
        )
        inputs = await self._inputs([r.synthesis_id for r in rows])
        return [from_row(r, inputs[r.synthesis_id]) for r in rows]

    async def delete(self, *, user_id: UUID, synthesis_id: UUID) -> None:
        """Delete one synthesis; its input links go by CASCADE, the analyses are kept."""
        deleted = (
            await self._execute(
                delete(syntheses)
                .where(syntheses.c.synthesis_id == synthesis_id, syntheses.c.user_id == user_id)
                .returning(syntheses.c.synthesis_id)
            )
        ).first()
        if deleted is None:
            raise NotFoundError(f"synthesis {synthesis_id} not found")
