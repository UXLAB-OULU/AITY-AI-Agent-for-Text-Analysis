"""Shared helpers for the API tests: an in-memory runtime and an httpx client."""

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


def make_runtime(store: InMemoryStore | None = None) -> Runtime:
    """A runtime on the in-memory fakes with a fresh master key and JWT secret."""
    store = store or InMemoryStore(clock=StepClock())
    return Runtime(
        jwt_secret=os.urandom(32),
        uow_factory=store.uow_factory,
        auth_service=AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS),
        apikey_service=ApiKeyService(store.uow_factory, FernetCipher(Fernet.generate_key())),
    )


def client_for(app: FastAPI, *, raise_app_exceptions: bool = True) -> httpx.AsyncClient:
    """An AsyncClient that calls the app in-process (lifespan is not run)."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    return httpx.AsyncClient(transport=transport, base_url=BASE_URL)
