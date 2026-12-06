"""GET /providers: the catalogue as the user may pick from it, Built-in pinned to one model."""

from __future__ import annotations

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.llm.registry import build_default_registry

from _api_fixtures import assert_error, client_for, make_runtime, register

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
                "id", "display_name", "tier", "default", "context_window", "latency_hint"
            }
    by_name = {p["name"]: p for p in providers}
    assert by_name["ollama"]["display_name"] == "AITY Built-in"
    assert by_name["ollama"]["requires_api_key"] is False
    assert all(by_name[n]["requires_api_key"] for n in ("gemini", "openai", "anthropic"))


async def test_built_in_offers_only_its_active_model():
    providers = await _providers(build_default_registry(ollama_model="gemma3:4b"))
    (ollama,) = [p for p in providers if p["name"] == "ollama"]
    assert [(m["id"], m["default"]) for m in ollama["models"]] == [("gemma3:4b", True)]


async def test_login_required():
    app = create_app(Settings(), runtime=make_runtime())
    async with client_for(app) as client:
        assert_error(await client.get("/api/v1/providers"), 401, "not_authenticated")
