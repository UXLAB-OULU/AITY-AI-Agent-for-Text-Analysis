"""Every GET route is read-only (ADR-005 §3.5): reviewed list plus a walk that compares the store."""

from __future__ import annotations

import re

import pytest

from aity_web.api import create_app
from aity_web.api.cookies import SESSION_COOKIE
from aity_web.api.settings import Settings
from aity_web.repositories.memory import InMemoryStore

from _api_fixtures import FakeKeyRegistry, client_for, make_runtime, register
from _service_fixtures import StepClock

pytestmark = pytest.mark.asyncio

#: Every GET route, reviewed as read-only. A new GET route fails this test until it is
#: checked to change no state, added here, and given sample values in PATH_SAMPLES.
READ_ONLY_GET_PATHS = {
    "/api/v1/health",
    "/api/v1/auth/me",
    "/api/v1/apikeys",
    "/api/v1/apikeys/{provider}",
}

#: Values tried for each path parameter: existing rows, missing rows and invalid input.
PATH_SAMPLES: dict[str, tuple[str, ...]] = {
    "provider": ("openai", "anthropic", "ollama", "not-a-provider"),
}

_PARAM = re.compile(r"{(\w+)}")


def _get_paths(app) -> set[str]:
    """GET paths from the OpenAPI schema (FastAPI includes routers lazily, so app.routes is not walkable)."""
    return {path for path, ops in app.openapi()["paths"].items() if "get" in ops}


def _expand(path: str) -> list[str]:
    """Every combination of sample values for the path's parameters."""
    urls = [path]
    for name in _PARAM.findall(path):
        assert name in PATH_SAMPLES, f"add sample values for path parameter {name!r} of {path}"
        urls = [u.replace(f"{{{name}}}", value) for u in urls for value in PATH_SAMPLES[name]]
    return urls


async def test_every_get_route_is_reviewed_as_read_only():
    app = create_app(Settings(), runtime=make_runtime())
    assert _get_paths(app) == READ_ONLY_GET_PATHS


async def test_no_get_route_changes_state():
    store = InMemoryStore(clock=StepClock())
    registry = FakeKeyRegistry()
    app = create_app(Settings(), runtime=make_runtime(store, registry=registry))

    async with client_for(app) as user:
        await register(user)
        for provider, key in (("openai", "sk-proj-abcdefghijklmnopqrstuvwxyz0123"), ("gemini", "AIza-key-9")):
            response = await user.post("/api/v1/apikeys", json={"provider": provider, "api_key": key})
            assert response.status_code == 200
        token = user.cookies[SESSION_COOKIE]

    callers = {
        "logged in": {SESSION_COOKIE: token},
        "anonymous": {},
        "stale cookie": {SESSION_COOKIE: "not.a.jwt"},
    }
    before = store._state.copy()
    urls = sorted(url for path in _get_paths(app) for url in _expand(path))
    assert len(urls) > len(READ_ONLY_GET_PATHS)  # parameters were expanded

    for label, cookies in callers.items():
        async with client_for(app, raise_app_exceptions=False) as client:
            for name, value in cookies.items():
                client.cookies.set(name, value)
            for url in urls:
                response = await client.get(url)
                assert response.status_code < 500, (label, url, response.text)
                assert store._state == before, f"GET {url} ({label}) changed stored state"
                assert registry.calls == [], f"GET {url} ({label}) called a provider"
                for header in response.headers.get_list("set-cookie"):  # never logs anyone in
                    assert "max-age=0" in header.lower(), (label, url, header)

    async with client_for(app) as client:  # the token still works: nothing was revoked
        client.cookies.set(SESSION_COOKIE, token)
        assert (await client.get("/api/v1/auth/me")).status_code == 200
