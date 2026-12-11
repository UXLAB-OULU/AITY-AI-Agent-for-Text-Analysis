"""apikey_service with FernetCipher and an injected test cipher."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from _service_fixtures import StepClock, add_user
from aity_web.repositories import NotFoundError
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.apikey_service import (
    API_KEY_MAX,
    HINT_HEAD,
    HINT_TAIL,
    ApiKeyInfo,
    ApiKeyService,
    InvalidApiKeyError,
    StoredKeyUnreadableError,
    UnsupportedKeyProviderError,
    key_hint,
    mask_api_key,
)
from aity_web.models.user_api_key import KEY_HINT_MAX
from aity_web.services.crypto import Cipher, CipherError, FernetCipher

KEY = "sk-test-0123456789abcdef"


class XorCipher:
    """A different cipher, to show the service only uses the two methods."""

    def encrypt(self, plaintext: bytes) -> bytes:
        return b"x:" + bytes(b ^ 0x5A for b in plaintext)

    def decrypt(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(b"x:"):
            raise CipherError("bad")
        return bytes(b ^ 0x5A for b in ciphertext[2:])


@pytest.fixture
def store():
    return InMemoryStore(clock=StepClock())


def fernet() -> FernetCipher:
    return FernetCipher(Fernet.generate_key())


@pytest.fixture(params=[fernet, XorCipher], ids=["fernet", "xor"])
def cipher(request):
    return request.param()


@pytest.fixture
def service(store, cipher):
    return ApiKeyService(store.uow_factory, cipher)


async def stored_ciphertext(store, user_id, provider):
    async with store.uow_factory() as uow:
        return (await uow.credentials.get(user_id=user_id, provider=provider)).ciphertext


def test_ciphers_follow_the_protocol():
    assert isinstance(fernet(), Cipher) and isinstance(XorCipher(), Cipher)


@pytest.mark.asyncio
async def test_set_get_roundtrip(store, service, cipher):
    alice = await add_user(store)
    info = await service.set_key(user_id=alice.id, provider="openai", api_key=f"  {KEY}\n")
    assert info.provider == "openai"
    assert await service.get_key(user_id=alice.id, provider="openai") == KEY
    ct = await stored_ciphertext(store, alice.id, "openai")
    assert KEY.encode() not in ct
    assert json.loads(cipher.decrypt(ct)) == {"apiKey": KEY, "provider": "openai"}


@pytest.mark.asyncio
async def test_missing_key_is_none(store, service):
    alice = await add_user(store)
    assert await service.get_key(user_id=alice.id, provider="gemini") is None


@pytest.mark.asyncio
async def test_replace_keeps_created_at(store, service):
    alice = await add_user(store)
    first = await service.set_key(user_id=alice.id, provider="anthropic", api_key="old-key")
    second = await service.set_key(user_id=alice.id, provider="anthropic", api_key="new-key")
    assert second.created_at == first.created_at and second.updated_at > first.updated_at
    assert await service.get_key(user_id=alice.id, provider="anthropic") == "new-key"


@pytest.mark.asyncio
async def test_list_shows_providers_only(store, service):
    alice = await add_user(store)
    await service.set_key(user_id=alice.id, provider="openai", api_key=KEY)
    await service.set_key(user_id=alice.id, provider="anthropic", api_key="other-key")
    infos = await service.list_keys(user_id=alice.id)
    assert [i.provider for i in infos] == ["anthropic", "openai"]
    assert [i.mask for i in infos] == ["\u2026-key", "sk-test-\u2026cdef"]
    assert KEY not in repr(infos)


@pytest.mark.asyncio
async def test_delete(store, service):
    alice = await add_user(store)
    await service.set_key(user_id=alice.id, provider="gemini", api_key=KEY)
    await service.delete_key(user_id=alice.id, provider="gemini")
    assert await service.get_key(user_id=alice.id, provider="gemini") is None
    with pytest.raises(NotFoundError):
        await service.delete_key(user_id=alice.id, provider="gemini")


@pytest.mark.asyncio
async def test_keys_are_per_user(store, service):
    alice, bob = await add_user(store, "alice"), await add_user(store, "bob")
    await service.set_key(user_id=alice.id, provider="openai", api_key=KEY)
    assert await service.get_key(user_id=bob.id, provider="openai") is None
    assert await service.list_keys(user_id=bob.id) == []
    with pytest.raises(NotFoundError):
        await service.delete_key(user_id=bob.id, provider="openai")


@pytest.mark.asyncio
async def test_unknown_user(service):
    with pytest.raises(NotFoundError):
        await service.set_key(user_id=uuid4(), provider="openai", api_key=KEY)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["ollama", "mistral", "OpenAI", ""])
async def test_only_cloud_providers(store, service, provider):
    alice = await add_user(store)
    with pytest.raises(UnsupportedKeyProviderError):
        await service.set_key(user_id=alice.id, provider=provider, api_key=KEY)
    with pytest.raises(UnsupportedKeyProviderError):
        await service.get_key(user_id=alice.id, provider=provider)
    with pytest.raises(UnsupportedKeyProviderError):
        await service.delete_key(user_id=alice.id, provider=provider)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad", ["", "   ", "sk with space", "sk-\u00e9", "sk-\x00", "a" * (API_KEY_MAX + 1), None]
)
async def test_invalid_keys(store, service, bad):
    alice = await add_user(store)
    with pytest.raises(InvalidApiKeyError) as info:
        await service.set_key(user_id=alice.id, provider="openai", api_key=bad)
    if isinstance(bad, str) and bad.strip():
        assert bad.strip() not in str(info.value)
    assert await service.list_keys(user_id=alice.id) == []


@pytest.mark.asyncio
async def test_ciphertext_moved_to_another_provider_is_refused(store, service):
    alice = await add_user(store)
    await service.set_key(user_id=alice.id, provider="openai", api_key=KEY)
    ct = await stored_ciphertext(store, alice.id, "openai")
    async with store.uow_factory() as uow:
        await uow.credentials.upsert(user_id=alice.id, provider="anthropic", ciphertext=ct, key_hint="hint")
        await uow.commit()
    with pytest.raises(StoredKeyUnreadableError) as info:
        await service.get_key(user_id=alice.id, provider="anthropic")
    assert KEY not in str(info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [b"not json", b"[]", b'{"provider":"openai"}',
                                     b'{"apiKey":"","provider":"openai"}', b"\xff\xfe"])
async def test_unreadable_payloads(store, service, cipher, payload):
    alice = await add_user(store)
    async with store.uow_factory() as uow:
        await uow.credentials.upsert(user_id=alice.id, provider="openai", ciphertext=cipher.encrypt(payload), key_hint="hint")
        await uow.commit()
    with pytest.raises(StoredKeyUnreadableError):
        await service.get_key(user_id=alice.id, provider="openai")


@pytest.mark.asyncio
@pytest.mark.parametrize("writer", [XorCipher, fernet], ids=["xor", "other-master-key"])
async def test_ciphertext_from_another_cipher_is_refused(store, writer):
    alice = await add_user(store)
    await ApiKeyService(store.uow_factory, writer()).set_key(
        user_id=alice.id, provider="gemini", api_key=KEY
    )
    with pytest.raises(StoredKeyUnreadableError):
        await ApiKeyService(store.uow_factory, fernet()).get_key(user_id=alice.id, provider="gemini")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra_fields",
    [{"baseURL": "https://openrouter.example/v1"}, {"extra": {"org": "o-1"}},
     {"baseURL": "https://x.example", "extra": {}}],
)
async def test_optional_payload_fields_are_accepted(store, service, cipher, extra_fields):
    alice = await add_user(store)
    payload = json.dumps({"apiKey": KEY, "provider": "openai", **extra_fields}).encode()
    async with store.uow_factory() as uow:
        await uow.credentials.upsert(user_id=alice.id, provider="openai", ciphertext=cipher.encrypt(payload), key_hint="hint")
        await uow.commit()
    assert await service.get_key(user_id=alice.id, provider="openai") == KEY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra_fields",
    [{"baseURL": 5}, {"baseURL": None}, {"extra": "x"}, {"extra": ["a"]}, {"apiKey": 123}],
)
async def test_optional_payload_fields_with_wrong_types_are_refused(store, service, cipher, extra_fields):
    alice = await add_user(store)
    payload = json.dumps({"apiKey": KEY, "provider": "openai", **extra_fields}).encode()
    async with store.uow_factory() as uow:
        await uow.credentials.upsert(user_id=alice.id, provider="openai", ciphertext=cipher.encrypt(payload), key_hint="hint")
        await uow.commit()
    with pytest.raises(StoredKeyUnreadableError):
        await service.get_key(user_id=alice.id, provider="openai")


def test_repr_has_no_secrets(store):
    key = Fernet.generate_key()
    text = repr(ApiKeyService(store.uow_factory, FernetCipher(key)))
    assert "FernetCipher" in text and key.decode() not in text


# --- key_hint and mask -------------------------------------------------------------

OPENAI_LIKE = "sk-proj-" + "A" * 40 + "xyz9"


@pytest.mark.parametrize(
    "key, hint, mask",
    [
        (OPENAI_LIKE, "sk-proj-xyz9", "sk-proj-\u2026xyz9"),
        ("AIzaSyB1" + "q" * 27 + "k9Qx", "AIzaSyB1k9Qx", "AIzaSyB1\u2026k9Qx"),
        ("x" * 20 + "abcd", "xxxxxxxxabcd", "xxxxxxxx\u2026abcd"),  # 24 chars: full hint
        ("x" * 19 + "abcd", "abcd", "\u2026abcd"),  # 23 chars: last 4 only
        ("short-key", "-key", "\u2026-key"),
        ("ab", "ab", "\u2026ab"),
    ],
)
def test_key_hint_rule_and_mask(key, hint, mask):
    assert key_hint(key) == hint
    assert mask_api_key(hint) == mask
    assert len(hint) <= KEY_HINT_MAX


def test_hint_never_shows_half_of_a_short_key():
    for n in range(1, 24):
        assert len(key_hint("k" * n)) <= min(n, HINT_TAIL)


def test_hint_width_matches_the_column():
    assert HINT_HEAD + HINT_TAIL == KEY_HINT_MAX


@pytest.mark.asyncio
async def test_set_key_stores_hint_and_returns_mask(store, service):
    alice = await add_user(store)
    info = await service.set_key(user_id=alice.id, provider="openai", api_key=f" {OPENAI_LIKE} ")
    assert info == ApiKeyInfo(
        provider="openai", mask="sk-proj-\u2026xyz9",
        created_at=info.created_at, updated_at=info.updated_at,
    )
    async with store.uow_factory() as uow:
        row = await uow.credentials.get(user_id=alice.id, provider="openai")
    assert row.key_hint == "sk-proj-xyz9"
    await service.set_key(user_id=alice.id, provider="openai", api_key="replaced-1234")
    assert [i.mask for i in await service.list_keys(user_id=alice.id)] == ["\u20261234"]


class NoDecrypt:
    """Cipher that fails the test if anything is decrypted."""

    def encrypt(self, plaintext: bytes) -> bytes:
        return b"t:" + plaintext[::-1]

    def decrypt(self, ciphertext: bytes) -> bytes:
        raise AssertionError("list_keys must not decrypt")


@pytest.mark.asyncio
async def test_list_keys_never_decrypts(store):
    alice = await add_user(store)
    service = ApiKeyService(store.uow_factory, NoDecrypt())
    await service.set_key(user_id=alice.id, provider="gemini", api_key=OPENAI_LIKE)
    infos = await service.list_keys(user_id=alice.id)
    assert [i.mask for i in infos] == ["sk-proj-\u2026xyz9"]
