"""PostgreSQL implementation of the user repository."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import insert, select, update

from aity_web.db.tables import users
from aity_web.models import User
from aity_web.repositories.base import NotFoundError, UserRepository
from aity_web.repositories.sqlalchemy._common import SqlRepo


class SqlAlchemyUserRepository(SqlRepo, UserRepository):
    """SQLAlchemy implementation of UserRepository."""

    async def add(self, *, username: str, password_hash: str) -> User:
        # Validate first: a bad username is a ValueError, never a CHECK failure.
        """Create a user; ConflictError if the username is taken."""
        user = User(id=uuid4(), username=username, password_hash=password_hash, created_at=self._now())
        await self._insert(
            insert(users).values(**user.model_dump()), f"username {username!r} is taken"
        )
        return user

    async def get(self, *, user_id: UUID) -> User:
        """Return the user; NotFoundError if there is none."""
        row = (await self._execute(select(users).where(users.c.id == user_id))).one_or_none()
        if row is None:
            raise NotFoundError(f"user {user_id} not found")
        return User.model_validate(row)

    async def get_by_username(self, *, username: str) -> User | None:
        """Return the user with this exact username, or None."""
        row = (
            await self._execute(select(users).where(users.c.username == username))
        ).one_or_none()
        return None if row is None else User.model_validate(row)

    async def update_password_hash(self, *, user_id: UUID, password_hash: str) -> None:
        """Replace the user's stored password hash; NotFoundError if there is no such user."""
        user = await self.get(user_id=user_id)
        # validate before SQL: an empty hash is a ValueError, never a CHECK failure
        checked = User.model_validate({**user.model_dump(), "password_hash": password_hash})
        await self._execute(
            update(users).where(users.c.id == user_id).values(password_hash=checked.password_hash)
        )

    async def set_tokens_valid_after(self, *, user_id: UUID, at: datetime) -> None:
        """Store `at` as the user's logout cut-off (tokens_valid_after); NotFoundError if no such user."""
        user = await self.get(user_id=user_id)
        # validate before SQL: a naive datetime is a ValueError, never stored as local time
        checked = User.model_validate({**user.model_dump(), "tokens_valid_after": at})
        await self._execute(
            update(users)
            .where(users.c.id == user_id)
            .values(tokens_valid_after=checked.tokens_valid_after)
        )
