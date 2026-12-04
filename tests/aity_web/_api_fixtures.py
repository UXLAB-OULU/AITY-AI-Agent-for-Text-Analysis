"""Shared helpers for the API tests: an in-memory runtime, a fake registry and an httpx client."""

from __future__ import annotations

import os

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI

from aity_web.api.runtime import Runtime
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.auth_service import AuthService
from aity_web.services.crypto import FernetCipher

from _service_fixtures import TEST_BCRYPT_ROUNDS, StepClock

BASE_URL = "https://test"  # https so the Secure cookie is sent (ADR-005 §6.8)
PASSWORD = "correct horse battery"


class FakeKeyRegistry:
    """Stands in for LLMProviderRegistry.check_api_key; records calls, raises `error` if set."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.error: BaseException | None = None

    async def check_api_key(self, name: str, api_key: str) -> None:
        self.calls.append((name, api_key))
        if self.error is not None:
            raise self.error


def make_runtime(
    store: InMemoryStore | None = None, *, registry: FakeKeyRegistry | None = None
) -> Runtime:
    """A runtime on the in-memory fakes with a fresh master key and JWT secret."""
    store = store or InMemoryStore(clock=StepClock())
    return Runtime(
        jwt_secret=os.urandom(32),
        uow_factory=store.uow_factory,
        auth_service=AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS),
        apikey_service=ApiKeyService(
            store.uow_factory,
            FernetCipher(Fernet.generate_key()),
            registry=registry or FakeKeyRegistry(),  # type: ignore[arg-type]
        ),
    )


def client_for(app: FastAPI, *, raise_app_exceptions: bool = True) -> httpx.AsyncClient:
    """An AsyncClient that calls the app in-process (lifespan is not run)."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    return httpx.AsyncClient(transport=transport, base_url=BASE_URL)


async def register(
    client: httpx.AsyncClient, username: str = "mintu", password: str = PASSWORD
) -> dict:
    """Create an account through the API (the client keeps the cookie) and return the body."""
    response = await client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()


def assert_error(response: httpx.Response, status: int, code: str) -> dict:
    """Check the single error shape and return the error object."""
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert body["error"]["message"]
    return body["error"]
