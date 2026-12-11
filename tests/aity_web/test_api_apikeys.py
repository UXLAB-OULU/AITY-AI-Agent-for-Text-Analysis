"""/api/v1/apikeys/*: store, list masks, read one mask, delete and check, per logged-in user."""

from __future__ import annotations

import pytest
import pytest_asyncio

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.llm.errors import ProviderError
from aity_web.models import UserApiKey
from aity_web.repositories.memory import InMemoryStore

from _api_fixtures import FakeKeyRegistry, assert_error, client_for, make_runtime, register
from _service_fixtures import StepClock

pytestmark = pytest.mark.asyncio

KEYS = "/api/v1/apikeys"
OPENAI_KEY = "sk-proj-abcdefghijklmnopqrstuvwxyz0123456789"
GEMINI_KEY = "AIzaSyD-short-gemini-k9"  # 23 characters: the hint keeps only the last 4


@pytest.fixture
def store():
    return InMemoryStore(clock=StepClock())


@pytest.fixture
def registry():
    return FakeKeyRegistry()


@pytest.fixture
def app(store, registry):
    return create_app(Settings(), runtime=make_runtime(store, registry=registry))


@pytest_asyncio.fixture
async def client(app):
    async with client_for(app) as c:
        await register(c)
        yield c


async def _save(client, provider="openai", key=OPENAI_KEY):
    return await client.post(KEYS, json={"provider": provider, "api_key": key})


# --- login required -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", KEYS),
        ("GET", KEYS),
        ("GET", f"{KEYS}/openai"),
        ("DELETE", f"{KEYS}/openai"),
        ("POST", f"{KEYS}/openai/check"),
    ],
)
async def test_every_route_needs_a_login(app, registry, method, path):
    async with client_for(app) as anonymous:
        response = await anonymous.request(
            method, path, json={"provider": "openai", "api_key": OPENAI_KEY} if method == "POST" else None
        )
    assert_error(response, 401, "not_authenticated")
    assert registry.calls == []


# --- store ----------------------------------------------------------------------------


async def test_save_returns_mask_and_never_the_key(client):
    response = await _save(client)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"provider", "mask", "created_at", "updated_at"}
    assert body["provider"] == "openai"
    assert body["mask"] == "sk-proj-…6789"
    assert OPENAI_KEY not in response.text


async def test_save_short_key_mask_shows_last_four_only(client):
    body = (await _save(client, "gemini", GEMINI_KEY)).json()
    assert body["mask"] == "…i-k9"


async def test_save_again_replaces_the_key(client, registry):
    first = (await _save(client)).json()
    second = (await _save(client, key="sk-proj-ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ9999")).json()
    assert second["created_at"] == first["created_at"]
    assert second["updated_at"] > first["updated_at"]
    assert second["mask"] == "sk-proj-…9999"
    assert len((await client.get(KEYS)).json()) == 1
    await client.post(f"{KEYS}/openai/check")
    assert registry.calls == [("openai", "sk-proj-ZZZZZZZZZZZZZZZZZZZZZZZZZZZZZZ9999")]


async def test_save_is_encrypted_at_rest(client, store):
    await _save(client)
    async with store.uow_factory() as uow:
        user = await uow.users.get_by_username(username="mintu")
        row: UserApiKey = await uow.credentials.get(user_id=user.id, provider="openai")
    assert OPENAI_KEY.encode() not in row.ciphertext
    assert row.key_hint == "sk-proj-6789"


@pytest.mark.parametrize("provider", ["ollama", "OpenAI", "mistral", ""])
async def test_save_refuses_providers_without_user_keys(client, provider):
    response = await _save(client, provider)
    assert_error(response, 422, "unsupported_provider")
    assert OPENAI_KEY not in response.text


@pytest.mark.parametrize("key", ["", "   ", "sk with spaces", "sk-äää", "k" * 513])
async def test_save_refuses_bad_keys_without_echoing_them(client, key):
    response = await _save(client, key=key)
    assert_error(response, 422, "invalid_api_key")
    if key.strip():
        assert key not in response.text
    assert (await client.get(KEYS)).json() == []


async def test_save_refuses_extra_fields_like_base_url(client):
    response = await client.post(
        KEYS, json={"provider": "openai", "api_key": OPENAI_KEY, "baseURL": "https://evil.example"}
    )
    assert_error(response, 422, "validation_error")
    assert OPENAI_KEY not in response.text


async def test_save_trims_surrounding_whitespace(client, registry):
    await _save(client, key=f"  {OPENAI_KEY}\n")
    await client.post(f"{KEYS}/openai/check")
    assert registry.calls == [("openai", OPENAI_KEY)]


# --- list and read --------------------------------------------------------------------


async def test_list_is_masked_and_ordered_by_provider(client):
    await _save(client, "openai")
    await _save(client, "gemini", GEMINI_KEY)
    response = await client.get(KEYS)
    assert response.status_code == 200
    assert [k["provider"] for k in response.json()] == ["gemini", "openai"]
    assert OPENAI_KEY not in response.text and GEMINI_KEY not in response.text


async def test_list_is_empty_for_a_new_user(client):
    assert (await client.get(KEYS)).json() == []


async def test_get_one_returns_its_mask(client):
    saved = (await _save(client)).json()
    response = await client.get(f"{KEYS}/openai")
    assert response.status_code == 200
    assert response.json() == saved


async def test_get_one_missing_is_404(client):
    assert_error(await client.get(f"{KEYS}/anthropic"), 404, "not_found")


async def test_get_one_unsupported_provider_is_422(client):
    assert_error(await client.get(f"{KEYS}/ollama"), 422, "unsupported_provider")


async def test_reading_never_decrypts(client, store):
    await _save(client)
    async with store.uow_factory() as uow:  # break the ciphertext: listing must still work
        user = await uow.users.get_by_username(username="mintu")
        row = await uow.credentials.get(user_id=user.id, provider="openai")
        await uow.credentials.upsert(
            user_id=user.id, provider="openai", ciphertext=b"broken", key_hint=row.key_hint
        )
        await uow.commit()
    assert (await client.get(KEYS)).status_code == 200
    assert (await client.get(f"{KEYS}/openai")).status_code == 200


# --- delete ---------------------------------------------------------------------------


async def test_delete_then_gone(client):
    await _save(client)
    response = await client.delete(f"{KEYS}/openai")
    assert response.status_code == 204 and response.content == b""
    assert_error(await client.get(f"{KEYS}/openai"), 404, "not_found")
    assert_error(await client.delete(f"{KEYS}/openai"), 404, "not_found")


async def test_delete_unsupported_provider_is_422(client):
    assert_error(await client.delete(f"{KEYS}/ollama"), 422, "unsupported_provider")


# --- check ----------------------------------------------------------------------------


async def test_check_ok_passes_the_plaintext_to_the_registry(client, registry):
    await _save(client)
    response = await client.post(f"{KEYS}/openai/check")
    assert response.status_code == 200
    assert response.json() == {"provider": "openai", "valid": True}
    assert registry.calls == [("openai", OPENAI_KEY)]
    assert OPENAI_KEY not in response.text


@pytest.mark.parametrize(
    ("error", "status", "code", "retry_after"),
    [
        (ProviderError("auth", "openai", status_code=401), 400, "provider_auth", None),
        (ProviderError("rate_limit", "openai", status_code=429, retry_after_s=4), 429,
         "provider_rate_limit", "4"),
        (ProviderError("unavailable", "openai", timed_out=True), 503, "provider_unavailable", None),
        (ProviderError("bad_request", "openai", status_code=404), 502, "provider_bad_request", None),
    ],
)
async def test_check_failures_map_through_provider_error(client, registry, error, status, code, retry_after):
    await _save(client)
    registry.error = error
    response = await client.post(f"{KEYS}/openai/check")
    assert_error(response, status, code)
    assert response.headers.get("Retry-After") == retry_after
    assert OPENAI_KEY not in response.text


async def test_check_without_a_stored_key_is_404_and_calls_nobody(client, registry):
    assert_error(await client.post(f"{KEYS}/openai/check"), 404, "not_found")
    assert registry.calls == []


async def test_check_unsupported_provider_is_422(client, registry):
    assert_error(await client.post(f"{KEYS}/ollama/check"), 422, "unsupported_provider")
    assert registry.calls == []


async def test_check_unreadable_key_is_409(client, store, registry):
    await _save(client)
    async with store.uow_factory() as uow:
        user = await uow.users.get_by_username(username="mintu")
        await uow.credentials.upsert(
            user_id=user.id, provider="openai", ciphertext=b"not-a-fernet-token", key_hint="sk-proj-6789"
        )
        await uow.commit()
    assert_error(await client.post(f"{KEYS}/openai/check"), 409, "stored_key_unreadable")
    assert registry.calls == []


async def test_check_does_not_change_the_stored_key(client):
    saved = (await _save(client)).json()
    await client.post(f"{KEYS}/openai/check")
    assert (await client.get(f"{KEYS}/openai")).json() == saved


# --- isolation and cross-site ---------------------------------------------------------


async def test_users_never_see_each_others_keys(app, client, registry):
    await _save(client)
    async with client_for(app) as other:
        await register(other, "alice")
        assert (await other.get(KEYS)).json() == []
        assert_error(await other.get(f"{KEYS}/openai"), 404, "not_found")
        assert_error(await other.delete(f"{KEYS}/openai"), 404, "not_found")
        assert_error(await other.post(f"{KEYS}/openai/check"), 404, "not_found")
    assert registry.calls == []
    assert (await client.get(f"{KEYS}/openai")).status_code == 200


async def test_cross_site_save_is_refused(client):
    response = await client.post(
        KEYS,
        json={"provider": "openai", "api_key": OPENAI_KEY},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    )
    assert_error(response, 403, "origin_check_failed")
    assert (await client.get(KEYS)).json() == []


async def test_cross_site_delete_and_check_are_refused(client, registry):
    await _save(client)
    cross = {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"}
    assert_error(await client.delete(f"{KEYS}/openai", headers=cross), 403, "origin_check_failed")
    assert_error(await client.post(f"{KEYS}/openai/check", headers=cross), 403, "origin_check_failed")
    assert registry.calls == []
    assert (await client.get(f"{KEYS}/openai")).status_code == 200
