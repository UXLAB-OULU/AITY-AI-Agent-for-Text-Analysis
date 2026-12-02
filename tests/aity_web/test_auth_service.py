"""AuthService on the in-memory fakes (bcrypt cost TEST_BCRYPT_ROUNDS)."""

from __future__ import annotations

import asyncio
import logging

import pytest
from passlib.hash import bcrypt_sha256

from aity_web.repositories.memory import InMemoryStore, InMemoryUserRepository
from aity_web.services import auth_service as mod
from aity_web.services.auth_service import (
    DEFAULT_ROUNDS,
    PASSWORD_MAX,
    AuthService,
    InvalidCredentialsError,
    InvalidPasswordError,
    InvalidUsernameError,
    RegistrationError,
    UsernameTakenError,
)

from _service_fixtures import TEST_BCRYPT_ROUNDS, StepClock, add_user

pytestmark = pytest.mark.asyncio

PW = "correct horse"


@pytest.fixture
def store():
    return InMemoryStore(clock=StepClock())


@pytest.fixture
def svc(store):
    return AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS)


async def stored_hash(store, username):
    async with store.uow_factory() as uow:
        return (await uow.users.get_by_username(username=username)).password_hash


@pytest.fixture
def thread_calls(monkeypatch):
    """Record every asyncio.to_thread call made by the service, then run it."""
    calls = []
    real = asyncio.to_thread

    async def spy(func, *args, **kwargs):
        calls.append((func, args))
        return await real(func, *args, **kwargs)

    monkeypatch.setattr(mod.asyncio, "to_thread", spy)
    return calls


# --- settings --------------------------------------------------------------------


async def test_default_cost_is_12():
    assert DEFAULT_ROUNDS == 12


@pytest.mark.parametrize("rounds", [3, 0, 32])
async def test_cost_out_of_bcrypt_range_refused(store, rounds):
    with pytest.raises(ValueError):
        AuthService(store.uow_factory, bcrypt_rounds=rounds)


async def test_dummy_hash_uses_the_configured_cost(svc):
    assert svc.bcrypt_rounds == TEST_BCRYPT_ROUNDS
    assert bcrypt_sha256.from_string(svc._dummy_hash).rounds == TEST_BCRYPT_ROUNDS


# --- register --------------------------------------------------------------------


async def test_register_stores_a_bcrypt_sha256_hash(svc, store):
    user = await svc.register(username="Mintu42", password=PW)
    assert user.username == "Mintu42"
    h = await stored_hash(store, "Mintu42")
    assert h.startswith(f"$bcrypt-sha256$v=2,t=2b,r={TEST_BCRYPT_ROUNDS}$")
    assert PW not in h


async def test_register_taken_username(svc, store):
    await add_user(store, "alice")
    with pytest.raises(UsernameTakenError):
        await svc.register(username="alice", password=PW)
    assert not isinstance(UsernameTakenError("x"), ValueError)  # 409, not a validation error


async def test_register_same_name_different_case_ok(svc):
    await svc.register(username="alice", password=PW)
    await svc.register(username="Alice", password=PW)


async def test_concurrent_registrations_one_wins(svc):
    results = await asyncio.gather(
        svc.register(username="race", password=PW),
        svc.register(username="race", password=PW),
        return_exceptions=True,
    )
    assert sum(isinstance(r, UsernameTakenError) for r in results) == 1
    assert sum(not isinstance(r, Exception) for r in results) == 1


@pytest.mark.parametrize("username", ["", "with space", "Järvi", "a-b", "a" * 65])
async def test_register_bad_username(svc, store, username, thread_calls):
    with pytest.raises(InvalidUsernameError) as info:
        await svc.register(username=username, password=PW)
    assert isinstance(info.value, (RegistrationError, ValueError))
    assert thread_calls == []  # refused before any hashing


@pytest.mark.parametrize("password", ["", "seven77", "x" * (PASSWORD_MAX + 1)])
async def test_register_bad_password_length(svc, password, thread_calls):
    with pytest.raises(InvalidPasswordError):
        await svc.register(username="alice", password=password)
    assert thread_calls == []


@pytest.mark.parametrize("password", ["eight888", "x" * PASSWORD_MAX, "ä" * PASSWORD_MAX, "        "])
async def test_register_password_length_bounds_ok(svc, password):
    user = await svc.register(username="alice", password=password)
    assert (await svc.authenticate(username="alice", password=password)).id == user.id


async def test_register_hashes_in_a_thread(svc, thread_calls):
    await svc.register(username="alice", password=PW)
    assert [args for _, args in thread_calls] == [(PW,)]


# --- authenticate ----------------------------------------------------------------


async def test_login_ok(svc):
    user = await svc.register(username="alice", password=PW)
    assert (await svc.authenticate(username="alice", password=PW)).id == user.id


async def test_login_wrong_password(svc):
    await svc.register(username="alice", password=PW)
    with pytest.raises(InvalidCredentialsError):
        await svc.authenticate(username="alice", password=PW + "!")


async def test_login_username_is_case_sensitive(svc):
    await svc.register(username="alice", password=PW)
    with pytest.raises(InvalidCredentialsError):
        await svc.authenticate(username="Alice", password=PW)


async def test_password_longer_than_72_bytes_fully_counts(svc):
    long_pw = "a" * 80
    await svc.register(username="alice", password=long_pw)
    with pytest.raises(InvalidCredentialsError):
        await svc.authenticate(username="alice", password="a" * 79 + "b")  # same first 72 bytes
    await svc.authenticate(username="alice", password=long_pw)


async def test_unknown_user_and_wrong_password_look_the_same(svc):
    await svc.register(username="alice", password=PW)
    with pytest.raises(InvalidCredentialsError) as unknown:
        await svc.authenticate(username="bob", password=PW)
    with pytest.raises(InvalidCredentialsError) as wrong:
        await svc.authenticate(username="alice", password="wrong password")
    assert str(unknown.value) == str(wrong.value) == "invalid username or password"


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("nobody", PW),  # unknown user
        ("bad name", PW),  # breaks the username rules: no DB lookup
        ("alice", "short"),  # too short
        ("alice", "x" * 5000),  # over the limit, and over libpass's 4096 bytes
    ],
)
async def test_failed_lookup_runs_the_dummy_check(svc, thread_calls, username, password):
    await svc.register(username="alice", password=PW)
    thread_calls.clear()
    with pytest.raises(InvalidCredentialsError):
        await svc.authenticate(username=username, password=password)
    assert len(thread_calls) == 1
    func, (checked_pw, checked_hash) = thread_calls[0]
    assert func == svc._check and checked_hash == svc._dummy_hash
    assert len(checked_pw) <= PASSWORD_MAX


async def test_login_checks_in_a_thread(svc, thread_calls):
    await svc.register(username="alice", password=PW)
    thread_calls.clear()
    await svc.authenticate(username="alice", password=PW)
    assert [f for f, _ in thread_calls] == [svc._check]


async def test_unreadable_stored_hash_fails_login(svc, store, caplog):
    await add_user(store, "alice")  # fixture hash "xxx..." is not a bcrypt hash
    with caplog.at_level(logging.ERROR), pytest.raises(InvalidCredentialsError):
        await svc.authenticate(username="alice", password=PW)
    assert "could not be checked" in caplog.text


# --- upgrade-only re-hash --------------------------------------------------------


async def test_lower_cost_hash_is_upgraded_on_login(store, svc):
    await svc.register(username="alice", password=PW)
    stronger = AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS + 1)
    user = await stronger.authenticate(username="alice", password=PW)
    h = await stored_hash(store, "alice")
    assert bcrypt_sha256.from_string(h).rounds == TEST_BCRYPT_ROUNDS + 1
    assert user.password_hash == h
    await stronger.authenticate(username="alice", password=PW)  # new hash still works


async def test_higher_cost_hash_is_never_downgraded(store, svc, thread_calls):
    stronger = AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS + 1)
    await stronger.register(username="alice", password=PW)
    before = await stored_hash(store, "alice")
    thread_calls.clear()
    await svc.authenticate(username="alice", password=PW)
    assert await stored_hash(store, "alice") == before
    assert len(thread_calls) == 1  # the check only, no re-hash


async def test_same_cost_is_not_rehashed(svc, store):
    await svc.register(username="alice", password=PW)
    before = await stored_hash(store, "alice")
    await svc.authenticate(username="alice", password=PW)
    assert await stored_hash(store, "alice") == before


async def test_wrong_password_never_upgrades(store, svc):
    await svc.register(username="alice", password=PW)
    before = await stored_hash(store, "alice")
    stronger = AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS + 1)
    with pytest.raises(InvalidCredentialsError):
        await stronger.authenticate(username="alice", password="wrong password")
    assert await stored_hash(store, "alice") == before


async def test_failed_upgrade_still_logs_in(store, svc, monkeypatch, caplog):
    user = await svc.register(username="alice", password=PW)
    before = await stored_hash(store, "alice")

    async def boom(self, *, user_id, password_hash):
        raise RuntimeError(f"db down; leaked {password_hash}")

    monkeypatch.setattr(InMemoryUserRepository, "update_password_hash", boom)
    stronger = AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS + 1)
    with caplog.at_level(logging.WARNING):
        got = await stronger.authenticate(username="alice", password=PW)
    assert got.id == user.id and got.password_hash == before
    assert await stored_hash(store, "alice") == before
    assert "upgrade failed" in caplog.text and "RuntimeError" in caplog.text
    assert "leaked" not in caplog.text and "$bcrypt" not in caplog.text
