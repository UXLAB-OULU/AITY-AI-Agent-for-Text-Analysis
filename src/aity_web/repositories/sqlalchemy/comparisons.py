"""PostgreSQL implementation of the comparison repository (ADR-010)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, update

from aity_web.db.tables import analysis_results, comparisons, sessions
from aity_web.models import ComparisonResult
from aity_web.repositories._identity import COMPARISON_IDENTITY, check_same_identity
from aity_web.repositories.base import ComparisonRepository, NotFoundError
from aity_web.repositories.sqlalchemy._common import SqlRepo, dump_row


def to_row(result: ComparisonResult) -> dict[str, Any]:
    """Convert a comparison to column values, with the JSON blobs as plain dicts."""
    return dump_row(result)


def from_row(row: Any) -> ComparisonResult:
    """Build a comparison from a database row; an unknown schema version is refused."""
    return ComparisonResult.model_validate(dict(row._mapping))


async def check_inputs(repo: SqlRepo, user_id: UUID, session_id: UUID, analysis_ids) -> None:
    """Check that every input analysis is the user's (NotFoundError) and in the session
    (ValueError). Shared with the synthesis repository.
    """
    found = dict(
        (
            await repo._execute(
                select(analysis_results.c.analysis_id, analysis_results.c.session_id).where(
                    analysis_results.c.analysis_id.in_(list(analysis_ids)),
                    analysis_results.c.user_id == user_id,
                )
            )
        ).all()
    )
    for aid in analysis_ids:
        if aid not in found:
            raise NotFoundError(f"analysis {aid} not found")
        if found[aid] != session_id:
            raise ValueError(f"input analysis {aid} is not in the result's session")


async def require_session(repo: SqlRepo, user_id: UUID, session_id: UUID) -> None:
    """Raise NotFoundError unless the session exists and belongs to the user."""
    found = (
        await repo._execute(
            select(sessions.c.id).where(sessions.c.id == session_id, sessions.c.user_id == user_id)
        )
    ).first()
    if found is None:
        raise NotFoundError(f"session {session_id} not found")


class SqlAlchemyComparisonRepository(SqlRepo, ComparisonRepository):
    """SQLAlchemy implementation of ComparisonRepository."""

    async def _owned(self, user_id: UUID, comparison_id: UUID) -> ComparisonResult:
        """Return the user's comparison or raise NotFoundError."""
        row = (
            await self._execute(
                select(comparisons).where(
                    comparisons.c.comparison_id == comparison_id, comparisons.c.user_id == user_id
                )
            )
        ).one_or_none()
        if row is None:
            raise NotFoundError(f"comparison {comparison_id} not found")
        return from_row(row)

    async def add(self, *, user_id: UUID, result: ComparisonResult) -> ComparisonResult:
        """Insert a result built by the service."""
        if result.user_id != user_id:
            raise ValueError("result.user_id does not match user_id")
        await check_inputs(self, user_id, result.session_id, result.analysis_ids)
        await self._insert(
            insert(comparisons).values(**to_row(result)),
            f"comparison id {result.comparison_id} already exists, or an input is gone",
        )
        return result

    async def replace(self, *, user_id: UUID, result: ComparisonResult) -> ComparisonResult:
        """Overwrite a stored result in place; identity fields may not change."""
        stored = await self._owned(user_id, result.comparison_id)
        check_same_identity(stored, result, COMPARISON_IDENTITY)
        await self._execute(
            update(comparisons)
            .where(
                comparisons.c.comparison_id == result.comparison_id,
                comparisons.c.user_id == user_id,
            )
            .values(**to_row(result))
        )
        return result

    async def get(self, *, user_id: UUID, comparison_id: UUID) -> ComparisonResult:
        """Return one of the user's comparisons."""
        return await self._owned(user_id, comparison_id)

    async def list_for_session(self, *, user_id: UUID, session_id: UUID) -> list[ComparisonResult]:
        """List a session's comparisons, newest first."""
        await require_session(self, user_id, session_id)
        result = await self._execute(
            select(comparisons)
            .where(comparisons.c.session_id == session_id, comparisons.c.user_id == user_id)
            .order_by(comparisons.c.created_at.desc(), comparisons.c.comparison_id)
        )
        return [from_row(r) for r in result]

    async def delete(self, *, user_id: UUID, comparison_id: UUID) -> None:
        """Delete one comparison; its input analyses are kept."""
        deleted = (
            await self._execute(
                delete(comparisons)
                .where(
                    comparisons.c.comparison_id == comparison_id, comparisons.c.user_id == user_id
                )
                .returning(comparisons.c.comparison_id)
            )
        ).first()
        if deleted is None:
            raise NotFoundError(f"comparison {comparison_id} not found")
