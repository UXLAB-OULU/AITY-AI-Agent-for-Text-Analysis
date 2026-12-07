"""Service for storing and reading users' encrypted cloud-provider API keys (BYOK)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from aity_web.models.user_api_key import CLOUD_PROVIDER_NAMES, CloudProviderName, UserApiKey
from aity_web.repositories.base import NotFoundError
from aity_web.services._common import UowFactory
from aity_web.services.crypto import Cipher, CipherError
from aity_web.services.jobs import JobStore, ensure_key_unused

if TYPE_CHECKING:
    from aity_web.llm.registry import LLMProviderRegistry

API_KEY_MAX = 512

# key_hint rule (ADR-005 §6.1): first 8 + last 4 characters; keys shorter than
# HINT_FULL_MIN keep only the last 4, so a hint never shows half of a short key.
HINT_HEAD = 8
HINT_TAIL = 4
HINT_FULL_MIN = 24
MASK_GAP = "\u2026"  # "…"


# --- errors ---


class ApiKeyError(ValueError):
    """Base class; messages never contain a key."""


class UnsupportedKeyProviderError(ApiKeyError):
    """Not one of the three cloud providers (e.g. "ollama")."""


class InvalidApiKeyError(ApiKeyError):
    """Empty, too long, or containing whitespace/non-ASCII characters."""


class StoredKeyUnreadableError(ApiKeyError):
    """The stored key cannot be decrypted; the user must enter it again."""


# --- service ---


@dataclass(frozen=True)
class ApiKeyInfo:
    """What the API may show about a stored key: never the key itself."""

    provider: CloudProviderName
    mask: str  # e.g. "sk-proj-…xyz9", built from key_hint
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: UserApiKey) -> ApiKeyInfo:
        """Build the info from a stored row without decrypting it."""
        return cls(
            provider=row.provider, mask=mask_api_key(row.key_hint),
            created_at=row.created_at, updated_at=row.updated_at,
        )


class ApiKeyService:
    """Stores, reads, lists and deletes a user's cloud-provider API keys."""

    def __init__(
        self,
        uow_factory: UowFactory,
        cipher: Cipher,
        *,
        registry: LLMProviderRegistry | None = None,
        jobs: JobStore | None = None,
    ) -> None:
        """Create the service; the registry is needed by check_key(), the job store blocks deletes."""
        self._uow_factory = uow_factory
        self._cipher = cipher
        self._registry = registry
        self._jobs = jobs

    def __repr__(self) -> str:
        return f"ApiKeyService(cipher={type(self._cipher).__name__})"

    async def set_key(
        self, *, user_id: UUID, provider: str, api_key: str
    ) -> ApiKeyInfo:
        """Store or replace the user's key for a provider and return its metadata."""
        provider = _check_provider(provider)
        key = _check_key(api_key)
        payload = json.dumps(
            {"apiKey": key, "provider": provider}, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
        ciphertext = self._cipher.encrypt(payload)
        async with self._uow_factory() as uow:
            row = await uow.credentials.upsert(
                user_id=user_id, provider=provider, ciphertext=ciphertext, key_hint=key_hint(key)
            )
            await uow.commit()
        return ApiKeyInfo.from_row(row)

    async def get_key(self, *, user_id: UUID, provider: str) -> str | None:
        """Return the plaintext key, or None if none is stored."""
        provider = _check_provider(provider)
        async with self._uow_factory() as uow:
            row = await uow.credentials.get(user_id=user_id, provider=provider)
        if row is None:
            return None
        return self._open(row.ciphertext, provider)

    async def get_info(self, *, user_id: UUID, provider: str) -> ApiKeyInfo | None:
        """Return the metadata (mask, timestamps) of one stored key without decrypting, or None."""
        provider = _check_provider(provider)
        async with self._uow_factory() as uow:
            row = await uow.credentials.get(user_id=user_id, provider=provider)
        return None if row is None else ApiKeyInfo.from_row(row)

    async def check_key(self, *, user_id: UUID, provider: str) -> CloudProviderName:
        """Ask the provider whether the stored key works; ProviderError if refused, NotFoundError if none."""
        provider = _check_provider(provider)
        if self._registry is None:
            raise RuntimeError("ApiKeyService was created without a provider registry")
        key = await self.get_key(user_id=user_id, provider=provider)  # no transaction left open
        if key is None:
            raise NotFoundError(f"no {provider} key stored")
        await self._registry.check_api_key(provider, key)
        return provider

    async def list_keys(self, *, user_id: UUID) -> list[ApiKeyInfo]:
        """List the user's stored keys as masks, without decrypting anything."""
        async with self._uow_factory() as uow:
            rows = await uow.credentials.list(user_id=user_id)
        return [ApiKeyInfo.from_row(r) for r in rows]

    async def delete_key(self, *, user_id: UUID, provider: str) -> None:
        """Delete the user's key for a provider; ApiKeyInUseError while a job of that provider waits or runs."""
        provider = _check_provider(provider)
        if self._jobs is not None:
            await ensure_key_unused(self._jobs, user_id=user_id, provider=provider)
        async with self._uow_factory() as uow:
            await uow.credentials.delete(user_id=user_id, provider=provider)
            await uow.commit()

    def _open(self, ciphertext: bytes, provider: str) -> str:
        """Decrypt a stored payload, check its shape and provider, and return the key."""
        unreadable = StoredKeyUnreadableError(
            f"the stored {provider} key cannot be read; enter it again"
        )
        try:
            payload = json.loads(self._cipher.decrypt(ciphertext).decode("utf-8"))
        except (CipherError, UnicodeDecodeError, ValueError):
            raise unreadable from None
        if not _payload_ok(payload, provider):
            raise unreadable
        return payload["apiKey"]


def key_hint(api_key: str) -> str:
    """Return the plaintext hint stored with a key: first 8 + last 4 characters, or the last 4 of a short key."""
    if len(api_key) >= HINT_FULL_MIN:
        return api_key[:HINT_HEAD] + api_key[-HINT_TAIL:]
    return api_key[-HINT_TAIL:]


def mask_api_key(hint: str) -> str:
    """Turn a stored key_hint into the display mask; works on the hint only, never decrypts."""
    if len(hint) == HINT_HEAD + HINT_TAIL:
        return hint[:HINT_HEAD] + MASK_GAP + hint[HINT_HEAD:]
    return MASK_GAP + hint


def _payload_ok(payload: object, provider: str) -> bool:
    """True if the payload is {apiKey, provider, baseURL?, extra?} for this provider."""
    if not isinstance(payload, dict) or payload.get("provider") != provider:
        return False
    key = payload.get("apiKey")
    if not isinstance(key, str) or not key:
        return False
    if "baseURL" in payload and not isinstance(payload["baseURL"], str):
        return False
    return "extra" not in payload or isinstance(payload["extra"], dict)


def _check_provider(provider: str) -> CloudProviderName:
    """Check that the provider takes a user key and return it."""
    if provider not in CLOUD_PROVIDER_NAMES:
        if provider == "ollama":
            raise UnsupportedKeyProviderError("AITY Built-in does not use an API key")
        raise UnsupportedKeyProviderError(
            f"API keys are only stored for {', '.join(CLOUD_PROVIDER_NAMES)}"
        )
    return provider  # type: ignore[return-value]


def _check_key(api_key: str) -> str:
    """Validate and strip an API key."""
    if not isinstance(api_key, str):
        raise InvalidApiKeyError("the API key must be text")
    key = api_key.strip()
    if not key:
        raise InvalidApiKeyError("the API key is empty")
    if len(key) > API_KEY_MAX:
        raise InvalidApiKeyError(f"the API key is longer than {API_KEY_MAX} characters")
    if any(not ("!" <= ch <= "~") for ch in key):  # printable ASCII, no spaces
        raise InvalidApiKeyError("the API key contains spaces or unexpected characters")
    return key


__all__ = [
    "API_KEY_MAX",
    "ApiKeyError",
    "ApiKeyInfo",
    "ApiKeyService",
    "InvalidApiKeyError",
    "StoredKeyUnreadableError",
    "UnsupportedKeyProviderError",
    "key_hint",
    "mask_api_key",
]
