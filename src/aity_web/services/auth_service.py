"""Account registration and password login (ADR-005)."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
from datetime import datetime, timezone
from typing import Final
from uuid import UUID

from passlib.context import CryptContext
from passlib.hash import bcrypt_sha256
from pydantic import TypeAdapter, ValidationError

from aity_web.models import User
from aity_web.models.user import USERNAME_MAX, Username
from aity_web.repositories.base import ConflictError, NotFoundError
from aity_web.services._common import UowFactory

log = logging.getLogger(__name__)

DEFAULT_ROUNDS: Final = 12
MIN_ROUNDS: Final = 4  # bcrypt's own floor
MAX_ROUNDS: Final = 31  # bcrypt's own ceiling
PASSWORD_MIN: Final = 8
PASSWORD_MAX: Final = 100  # characters; 100 x 4 UTF-8 bytes stays far under libpass's 4096

_USERNAME: Final = TypeAdapter(Username)


class AuthError(Exception):
    """Base class for registration and login errors."""


class InvalidCredentialsError(AuthError):
    """Login failed; the same error for an unknown username and a wrong password."""

    def __init__(self) -> None:
        """Create the error with its fixed, user-safe message."""
        super().__init__("invalid username or password")


class InvalidInviteCodeError(AuthError):
    """Registration needs an invite code and the one given is missing or wrong."""

    def __init__(self) -> None:
        """Create the error with its fixed message; it never repeats the code."""
        super().__init__("the invite code is missing or wrong")


class UsernameTakenError(AuthError):
    """Registration failed because the username already exists."""


class RegistrationError(AuthError, ValueError):
    """Registration input breaks the username or password rules."""


class InvalidUsernameError(RegistrationError):
    """The username is not 1-64 ASCII letters or digits."""


class InvalidPasswordError(RegistrationError):
    """The password is shorter than PASSWORD_MIN or longer than PASSWORD_MAX characters."""


def utc(moment: datetime) -> datetime:
    """Return an aware time converted to UTC; a naive time is a ValueError."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("a timezone-aware datetime is required")
    return moment.astimezone(timezone.utc)


def _username_ok(username: str) -> bool:
    """Return True if the username matches the account rules."""
    try:
        _USERNAME.validate_python(username)
    except ValidationError:
        return False
    return True


def _password_ok(password: str) -> bool:
    """Return True if the password length is within the account rules."""
    return isinstance(password, str) and PASSWORD_MIN <= len(password) <= PASSWORD_MAX


class AuthService:
    """Creates accounts and checks passwords with libpass bcrypt_sha256."""

    def __init__(
        self,
        uow_factory: UowFactory,
        *,
        bcrypt_rounds: int = DEFAULT_ROUNDS,
        invite_code: str | None = None,
    ) -> None:
        """Create the service; builds the dummy hash once, at the configured cost.

        With an invite_code, register() accepts only callers who give it (ADR-005 §3.3);
        None leaves registration open (development and tests).
        """
        if not MIN_ROUNDS <= bcrypt_rounds <= MAX_ROUNDS:
            raise ValueError(f"bcrypt_rounds must be {MIN_ROUNDS}-{MAX_ROUNDS}, got {bcrypt_rounds}")
        if invite_code is not None and not invite_code:
            raise ValueError("invite_code must not be empty; use None for open registration")
        self._uow_factory = uow_factory
        self._invite_code = invite_code.encode("utf-8") if invite_code is not None else None
        self._rounds = bcrypt_rounds
        self._ctx = CryptContext(schemes=["bcrypt_sha256"], bcrypt_sha256__rounds=bcrypt_rounds)
        # checked when the username does not exist, so both login failures cost one hash check
        self._dummy_hash = self._ctx.hash(secrets.token_urlsafe(32))

    @property
    def bcrypt_rounds(self) -> int:
        """The bcrypt cost used for new hashes."""
        return self._rounds

    @property
    def invite_required(self) -> bool:
        """True if register() needs the invite code."""
        return self._invite_code is not None

    async def register(
        self, *, username: str, password: str, invite_code: str | None = None
    ) -> User:
        """Create an account; InvalidInviteCodeError first, then RegistrationError for bad
        input, UsernameTakenError if taken."""
        if not self._invite_ok(invite_code):  # before the other checks and before any hashing
            raise InvalidInviteCodeError()
        if not _username_ok(username):
            raise InvalidUsernameError(f"username must be 1-{USERNAME_MAX} letters or digits")
        if not _password_ok(password):
            raise InvalidPasswordError(
                f"password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters"
            )
        password_hash = await asyncio.to_thread(self._ctx.hash, password)  # no transaction open
        async with self._uow_factory() as uow:
            try:
                user = await uow.users.add(username=username, password_hash=password_hash)
            except ConflictError as exc:
                raise UsernameTakenError(f"username {username!r} is taken") from exc
            await uow.commit()
        return user

    def _invite_ok(self, given: str | None) -> bool:
        """True if no code is required, or the given one matches (constant-time comparison)."""
        if self._invite_code is None:
            return True
        if not isinstance(given, str):
            return False
        return hmac.compare_digest(given.encode("utf-8"), self._invite_code)

    async def authenticate(self, *, username: str, password: str) -> User:
        """Return the user for a correct username and password; else InvalidCredentialsError."""
        user = None
        if _username_ok(username):
            async with self._uow_factory() as uow:
                user = await uow.users.get_by_username(username=username)
        if user is None or not _password_ok(password):
            # same work as a real check; the slice keeps any input under libpass's size limit
            await asyncio.to_thread(self._check, str(password)[:PASSWORD_MAX], self._dummy_hash)
            raise InvalidCredentialsError()
        if not await asyncio.to_thread(self._check, password, user.password_hash):
            raise InvalidCredentialsError()
        if self._needs_upgrade(user.password_hash):
            return await self._upgrade(user, password)
        return user

    async def logout(self, *, user_id: UUID, now: datetime | None = None) -> datetime:
        """Reject every token of the user issued before now (all devices); return the stored cut-off."""
        cutoff = utc(now or datetime.now(timezone.utc))  # full precision, like the token's iat
        async with self._uow_factory() as uow:
            await uow.users.set_tokens_valid_after(user_id=user_id, at=cutoff)
            await uow.commit()
        return cutoff

    async def user_for_token(self, *, user_id: UUID, issued_at: datetime) -> User | None:
        """Return the token's user; None if the account is gone or the token predates a logout."""
        async with self._uow_factory() as uow:
            try:
                user = await uow.users.get(user_id=user_id)
            except NotFoundError:
                return None
        if user.tokens_valid_after is not None and issued_at < user.tokens_valid_after:
            return None
        return user

    def _check(self, password: str, stored_hash: str) -> bool:
        """Check a password against a stored hash; an unreadable hash counts as a mismatch."""
        try:
            return self._ctx.verify(password, stored_hash)
        except (ValueError, TypeError) as exc:
            log.error("stored password hash could not be checked (%s)", type(exc).__name__)
            return False

    def _needs_upgrade(self, stored_hash: str) -> bool:
        """Return True only if the stored hash has a lower cost than the current setting."""
        try:
            return bcrypt_sha256.from_string(stored_hash).rounds < self._rounds
        except (ValueError, TypeError):
            return False

    async def _upgrade(self, user: User, password: str) -> User:
        """Re-hash at the current cost and save it; a failure is logged and login still succeeds."""
        try:
            new_hash = await asyncio.to_thread(self._ctx.hash, password)
            async with self._uow_factory() as uow:
                await uow.users.update_password_hash(user_id=user.id, password_hash=new_hash)
                await uow.commit()
        except Exception as exc:
            log.warning("password hash upgrade failed for user %s (%s)", user.id, type(exc).__name__)
            return user
        return user.model_copy(update={"password_hash": new_hash})


__all__ = [
    "DEFAULT_ROUNDS",
    "MAX_ROUNDS",
    "MIN_ROUNDS",
    "PASSWORD_MAX",
    "PASSWORD_MIN",
    "AuthError",
    "AuthService",
    "InvalidCredentialsError",
    "InvalidInviteCodeError",
    "InvalidPasswordError",
    "InvalidUsernameError",
    "RegistrationError",
    "UsernameTakenError",
    "utc",
]
