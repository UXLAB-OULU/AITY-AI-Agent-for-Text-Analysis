"""PostgreSQL implementation of the credential repository (encrypted BYOK keys)."""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from aity_web.db.tables import user_api_keys, users
from aity_web.models import CloudProviderName, UserApiKey
from aity_web.repositories.base import CredentialRepository, NotFoundError
from aity_web.repositories.sqlalchemy._common import SqlRepo

# every column except the surrogate id, which the domain model does not carry
_COLUMNS = [c for c in user_api_keys.c if c.name != "id"]


class SqlAlchemyCredentialRepository(SqlRepo, CredentialRepository):
    """SQLAlchemy implementation of CredentialRepository; stores ciphertext only."""

    async def upsert(
        self, *, user_id: UUID, provider: CloudProviderName, ciphertext: bytes, key_hint: str
    ) -> UserApiKey:
        """Insert or replace the ciphertext and key hint for a provider; NotFoundError for an unknown user."""
        now = self._now()
        # Validate first: a bad provider or hint is a ValueError, never a CHECK failure.
        UserApiKey(
            user_id=user_id, provider=provider, ciphertext=ciphertext, key_hint=key_hint,
            created_at=now, updated_at=now,
        )
        exists = (await self._execute(select(users.c.id).where(users.c.id == user_id))).first()
        if exists is None:
            raise NotFoundError(f"user {user_id} not found")
        stmt = insert(user_api_keys).values(
            id=uuid4(), user_id=user_id, provider=provider, ciphertext=ciphertext,
            key_hint=key_hint, created_at=now, updated_at=now,
        )
        # replace keeps id and created_at
        stmt = stmt.on_conflict_do_update(
            constraint="uq_user_api_keys_user_provider",
            set_={"ciphertext": stmt.excluded.ciphertext, "key_hint": stmt.excluded.key_hint,
                  "updated_at": stmt.excluded.updated_at},
        ).returning(*_COLUMNS)
        # a user deleted by a concurrent transaction -> ConflictError
        row = (await self._insert(stmt, f"user {user_id} is gone")).one()
        return UserApiKey.model_validate(row)

    async def get(self, *, user_id: UUID, provider: CloudProviderName) -> UserApiKey | None:
        """Return the stored key for a provider, or None."""
        row = (
            await self._execute(
                select(*_COLUMNS).where(
                    user_api_keys.c.user_id == user_id, user_api_keys.c.provider == provider
                )
            )
        ).one_or_none()
        return None if row is None else UserApiKey.model_validate(row)

    async def list(self, *, user_id: UUID) -> list[UserApiKey]:
        """List the user's stored keys, ordered by provider."""
        result = await self._execute(
            select(*_COLUMNS)
            .where(user_api_keys.c.user_id == user_id)
            .order_by(user_api_keys.c.provider)
        )
        return [UserApiKey.model_validate(r) for r in result]

    async def delete(self, *, user_id: UUID, provider: CloudProviderName) -> None:
        """Delete the stored key for a provider; NotFoundError if there is none."""
        result = await self._execute(
            delete(user_api_keys)
            .where(user_api_keys.c.user_id == user_id, user_api_keys.c.provider == provider)
            .returning(user_api_keys.c.id)
        )
        if result.first() is None:
            raise NotFoundError(f"no {provider} key for user {user_id}")
