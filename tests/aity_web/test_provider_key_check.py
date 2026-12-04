"""check_api_key: one cheap model-list call per cloud adapter, mapped to ProviderError by the registry."""

from __future__ import annotations

from types import SimpleNamespace

import anthropic
import httpx
import openai
import pytest
from google.genai import errors as genai_errors

from aity_web.llm.catalog import load_catalog
from aity_web.llm.errors import ProviderError
from aity_web.llm.providers.anthropic import AnthropicProvider
from aity_web.llm.providers.base import BaseProviderAdapter
from aity_web.llm.providers.gemini import GeminiProvider
from aity_web.llm.providers.ollama import OllamaProvider
from aity_web.llm.providers.openai import OpenAIProvider
from aity_web.llm.registry import build_default_registry

pytestmark = pytest.mark.asyncio


class _FakeListClient:
    """Async context manager whose models.list() records its arguments and returns or raises."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.calls: list[dict] = []
        self.entered = self.exited = False
        self._error = error
        self.models = SimpleNamespace(list=self._list)

    async def _list(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return SimpleNamespace(data=[])

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, *exc):
        self.exited = True
        return None


def _patch(monkeypatch, adapter, fake, keys):
    def make(key):
        keys.append(key)
        return fake
    monkeypatch.setattr(adapter, "_make_check_client", make)


@pytest.mark.parametrize(
    ("adapter_cls", "expected_kwargs"),
    [
        (OpenAIProvider, {}),
        (AnthropicProvider, {"limit": 1}),
        (GeminiProvider, None),  # checked below: config with page_size=1
    ],
)
async def test_check_lists_models_once_with_the_key(monkeypatch, adapter_cls, expected_kwargs):
    adapter, fake, keys = adapter_cls(), _FakeListClient(), []
    _patch(monkeypatch, adapter, fake, keys)
    await adapter.check_api_key(api_key="k-123")
    assert keys == ["k-123"]
    assert len(fake.calls) == 1 and fake.entered and fake.exited
    if expected_kwargs is not None:
        assert fake.calls[0] == expected_kwargs
    else:
        assert fake.calls[0]["config"].page_size == 1


@pytest.mark.parametrize("adapter_cls", [OpenAIProvider, AnthropicProvider, GeminiProvider])
async def test_check_needs_a_key_before_any_call(monkeypatch, adapter_cls):
    adapter, fake, keys = adapter_cls(), _FakeListClient(), []
    _patch(monkeypatch, adapter, fake, keys)
    with pytest.raises(ValueError, match="API key is required"):
        await adapter.check_api_key(api_key=None)
    assert keys == [] and fake.calls == []


async def test_ollama_has_no_key_to_check():
    with pytest.raises(NotImplementedError):
        await OllamaProvider().check_api_key(api_key="x")


async def test_check_clients_use_a_short_timeout_and_no_retries():
    assert BaseProviderAdapter.check_timeout_s == 15.0
    oa = OpenAIProvider()._make_check_client("sk-test")
    assert oa.timeout == 15.0 and oa.max_retries == 0
    an = AnthropicProvider()._make_check_client("sk-ant-test")
    assert an.timeout == 15.0 and an.max_retries == 0
    GeminiProvider()._make_check_client("g-test")  # builds offline


# --- registry -------------------------------------------------------------------------


def _request(url: str) -> httpx.Request:
    return httpx.Request("GET", url)


def _openai_401() -> openai.AuthenticationError:
    response = httpx.Response(401, request=_request("https://api.openai.com/v1/models"))
    return openai.AuthenticationError("Incorrect API key provided: sk-proj-leak", response=response, body=None)


def _anthropic_429() -> anthropic.RateLimitError:
    response = httpx.Response(
        429, headers={"retry-after": "3"}, request=_request("https://api.anthropic.com/v1/models")
    )
    return anthropic.RateLimitError("rate limited", response=response, body=None)


def _gemini_bad_key() -> genai_errors.ClientError:
    body = {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "API key not valid.",
                      "details": [{"reason": "API_KEY_INVALID"}]}}
    return genai_errors.ClientError(400, body)


@pytest.fixture
def registry():
    return build_default_registry(load_catalog(), ollama_base_url="http://ollama.invalid:11434")


@pytest.mark.parametrize(
    ("provider", "error", "kind"),
    [
        ("openai", _openai_401(), "auth"),
        ("anthropic", _anthropic_429(), "rate_limit"),
        ("gemini", _gemini_bad_key(), "auth"),
        ("openai", openai.APITimeoutError(request=_request("https://api.openai.com/v1/models")), "unavailable"),
    ],
)
async def test_registry_maps_check_failures(monkeypatch, registry, provider, error, kind):
    adapter = registry.adapter(provider)
    _patch(monkeypatch, adapter, _FakeListClient(error), [])
    with pytest.raises(ProviderError) as info:
        await registry.check_api_key(provider, "k-123")
    assert info.value.kind == kind and info.value.provider == provider
    assert info.value.__cause__ is error
    assert "leak" not in info.value.user_message


async def test_registry_passes_on_success_and_unmapped_errors(monkeypatch, registry):
    _patch(monkeypatch, registry.adapter("openai"), _FakeListClient(), [])
    assert await registry.check_api_key("openai", "k-123") is None
    _patch(monkeypatch, registry.adapter("anthropic"), _FakeListClient(RuntimeError("bug")), [])
    with pytest.raises(RuntimeError, match="bug"):
        await registry.check_api_key("anthropic", "k-123")


async def test_registry_refuses_providers_without_keys(registry):
    with pytest.raises(ValueError, match="takes no API key"):
        await registry.check_api_key("ollama", "x")
