"""GET /providers: the catalogue as the user may pick from it, Built-in pinned to one model."""

from __future__ import annotations

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.llm.registry import build_default_registry

from _api_fixtures import assert_error, client_for, make_runtime, register
from _catalog_fixtures import INACTIVE_OLLAMA_MODEL, catalog_with_inactive_builtin_model

pytestmark = pytest.mark.asyncio


async def _providers(registry=None) -> list[dict]:
    app = create_app(Settings(), runtime=make_runtime(providers=registry))
    async with client_for(app) as client:
        await register(client)
        response = await client.get("/api/v1/providers")
    assert response.status_code == 200, response.text
    return response.json()


async def test_lists_every_offered_provider_with_one_default_each():
    providers = await _providers()
    assert [p["name"] for p in providers] == ["gemini", "openai", "anthropic", "ollama"]
    for provider in providers:
        assert set(provider) == {"name", "display_name", "requires_api_key", "models"}
        assert sum(m["default"] for m in provider["models"]) == 1
        for model in provider["models"]:  # catalogue internals stay on the server
            assert set(model) == {
                "id", "display_name", "tier", "default", "context_window", "max_input_words",
                "latency_hint",
            }
    by_name = {p["name"]: p for p in providers}
    assert by_name["ollama"]["display_name"] == "AITY Built-in"
    assert by_name["ollama"]["requires_api_key"] is False
    assert all(by_name[n]["requires_api_key"] for n in ("gemini", "openai", "anthropic"))


async def test_built_in_offers_only_its_active_model():
    providers = await _providers(build_default_registry(catalog_with_inactive_builtin_model(), ollama_model=INACTIVE_OLLAMA_MODEL))
    (ollama,) = [p for p in providers if p["name"] == "ollama"]
    assert [(m["id"], m["default"]) for m in ollama["models"]] == [(INACTIVE_OLLAMA_MODEL, True)]


async def test_word_cap_is_shown_for_built_in_only():
    """ADR-007: the UI warns before submit from max_input_words; cloud models have none."""
    by_name = {p["name"]: p for p in await _providers()}
    assert [m["max_input_words"] for m in by_name["ollama"]["models"]] == [5000]
    for name in ("gemini", "openai", "anthropic"):
        assert all(m["max_input_words"] is None for m in by_name[name]["models"])


async def test_login_required():
    app = create_app(Settings(), runtime=make_runtime())
    async with client_for(app) as client:
        assert_error(await client.get("/api/v1/providers"), 401, "not_authenticated")
