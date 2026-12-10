"""/api/v1/auth/*: register, login, me, logout, the session cookie and get_current_user."""

from __future__ import annotations

import dataclasses
import os
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from uuid import uuid4

import pytest
import pytest_asyncio

from aity_web.api import create_app
from aity_web.api.cookies import SESSION_COOKIE
from aity_web.api.settings import Settings
from aity_web.api.tokens import create_token
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.auth_service import AuthService

from _api_fixtures import PASSWORD, assert_error, client_for, make_runtime, register
from _service_fixtures import TEST_BCRYPT_ROUNDS, StepClock

pytestmark = pytest.mark.asyncio

AUTH = "/api/v1/auth"


@pytest.fixture
def store():
    return InMemoryStore(clock=StepClock())


@pytest.fixture
def runtime(store):
    return make_runtime(store)


@pytest.fixture
def app(runtime):
    return create_app(Settings(), runtime=runtime)


@pytest_asyncio.fixture
async def client(app):
    async with client_for(app) as c:
        yield c


def _set_cookie(response) -> SimpleCookie:
    """Parse the Set-Cookie header of a response (exactly one expected)."""
    headers = response.headers.get_list("set-cookie")
    assert len(headers) == 1, headers
    jar = SimpleCookie()
    jar.load(headers[0])
    assert list(jar) == [SESSION_COOKIE]
    return jar


def _raw_set_cookie(response) -> str:
    return response.headers["set-cookie"].lower()


def _assert_session_cookie(response) -> str:
    """Check every attribute ADR-005 §3.4 asks for and return the token."""
    morsel = _set_cookie(response)[SESSION_COOKIE]
    raw = _raw_set_cookie(response)
    assert "httponly" in raw and "secure" in raw and "samesite=lax" in raw
    assert morsel["path"] == "/"
    assert morsel["max-age"] == str(7 * 24 * 3600)
    assert morsel["domain"] == ""  # __Host- forbids Domain
    assert morsel.value
    return morsel.value


def _assert_cookie_cleared(response) -> None:
    morsel = _set_cookie(response)[SESSION_COOKIE]
    raw = _raw_set_cookie(response)
    assert morsel["max-age"] == "0" and morsel["path"] == "/"
    assert "secure" in raw  # a __Host- deletion without Secure is ignored by browsers


async def _user(store, username="mintu"):
    async with store.uow_factory() as uow:
        return await uow.users.get_by_username(username=username)


# --- register -------------------------------------------------------------------------


async def test_register_creates_user_sets_cookie_and_hides_the_token(client, store):
    response = await client.post(f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD})
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "username", "created_at"}
    assert body["username"] == "mintu"
    token = _assert_session_cookie(response)
    assert token not in response.text
    assert str((await _user(store)).id) == body["id"]


async def test_register_logs_the_user_in(client):
    created = await register(client)
    me = await client.get(f"{AUTH}/me")
    assert me.status_code == 200
    assert me.json() == created


async def test_register_taken_username_is_409_without_the_name(client):
    await register(client)
    response = await client.post(f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD})
    err = assert_error(response, 409, "username_taken")
    assert "mintu" not in err["message"]
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    ("username", "password", "code"),
    [
        ("min tu", PASSWORD, "invalid_username"),
        ("mintü", PASSWORD, "invalid_username"),
        ("", PASSWORD, "invalid_username"),
        ("u" * 65, PASSWORD, "invalid_username"),
        ("mintu", "short", "invalid_password"),
        ("mintu", "p" * 101, "invalid_password"),
    ],
)
async def test_register_rule_violations_are_422(client, store, username, password, code):
    response = await client.post(f"{AUTH}/register", json={"username": username, "password": password})
    assert_error(response, 422, code)
    assert password not in response.text
    assert await _user(store) is None


async def test_register_unknown_fields_and_huge_bodies_are_validation_errors(client):
    extra = await client.post(
        f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD, "admin": True}
    )
    assert_error(extra, 422, "validation_error")
    huge = await client.post(f"{AUTH}/register", json={"username": "mintu", "password": "p" * 5000})
    assert_error(huge, 422, "validation_error")
    assert "ppppp" not in huge.text


# --- login ----------------------------------------------------------------------------


async def test_login_sets_a_fresh_cookie(app):
    async with client_for(app) as first:
        await register(first)
    async with client_for(app) as second:
        response = await second.post(f"{AUTH}/login", json={"username": "mintu", "password": PASSWORD})
        assert response.status_code == 200
        assert response.json()["username"] == "mintu"
        token = _assert_session_cookie(response)
        assert token not in response.text
        assert (await second.get(f"{AUTH}/me")).status_code == 200


@pytest.mark.parametrize(
    ("username", "password"),
    [("mintu", "wrong password"), ("nobody", PASSWORD), ("bad name!", PASSWORD), ("mintu", "x")],
)
async def test_login_failures_look_the_same(app, username, password):
    async with client_for(app) as c:
        await register(c)
    async with client_for(app) as c:
        response = await c.post(f"{AUTH}/login", json={"username": username, "password": password})
        err = assert_error(response, 401, "invalid_credentials")
        assert err["message"] == "Invalid username or password."
        assert "set-cookie" not in response.headers
        assert_error(await c.get(f"{AUTH}/me"), 401, "not_authenticated")


async def test_login_is_case_sensitive(app):
    async with client_for(app) as c:
        await register(c)
        response = await c.post(f"{AUTH}/login", json={"username": "Mintu", "password": PASSWORD})
    assert_error(response, 401, "invalid_credentials")


# --- me and get_current_user ----------------------------------------------------------


async def test_me_without_cookie_is_401_and_sets_no_cookie(client):
    response = await client.get(f"{AUTH}/me")
    assert_error(response, 401, "not_authenticated")
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("kind", ["garbage", "other_secret", "expired", "unknown_user"])
async def test_me_with_a_bad_cookie_is_401_and_clears_it(app, runtime, kind):
    user_id = uuid4()
    if kind != "unknown_user":
        async with client_for(app) as c:
            user_id = (await register(c))["id"]
    tokens = {
        "garbage": "not.a.jwt",
        "other_secret": create_token(user_id, os.urandom(32)),
        "expired": create_token(
            user_id, runtime.jwt_secret, now=datetime.now(timezone.utc) - timedelta(days=8)
        ),
        "unknown_user": create_token(user_id, runtime.jwt_secret),
    }
    async with client_for(app) as c:
        c.cookies.set(SESSION_COOKIE, tokens[kind])
        response = await c.get(f"{AUTH}/me")
    assert_error(response, 401, "not_authenticated")
    _assert_cookie_cleared(response)


async def test_token_in_authorization_header_is_ignored(app, runtime):
    async with client_for(app) as c:
        user_id = (await register(c))["id"]
    token = create_token(user_id, runtime.jwt_secret)
    async with client_for(app) as c:
        response = await c.get(f"{AUTH}/me", headers={"Authorization": f"Bearer {token}"})
    assert_error(response, 401, "not_authenticated")  # cookie only in v1


async def test_cookie_with_a_valid_token_from_outside_works(app, runtime):
    async with client_for(app) as c:
        user_id = (await register(c))["id"]
    async with client_for(app) as c:
        c.cookies.set(SESSION_COOKIE, create_token(user_id, runtime.jwt_secret))
        assert (await c.get(f"{AUTH}/me")).json()["id"] == user_id


# --- logout ---------------------------------------------------------------------------


async def test_logout_clears_cookie_and_revokes_the_token(app, store):
    async with client_for(app) as c:
        await register(c)
        token = c.cookies[SESSION_COOKIE]
        response = await c.post(f"{AUTH}/logout")
        assert response.status_code == 204 and response.content == b""
        _assert_cookie_cleared(response)
        assert_error(await c.get(f"{AUTH}/me"), 401, "not_authenticated")
    cutoff = (await _user(store)).tokens_valid_after
    assert cutoff is not None
    async with client_for(app) as replay:  # the old token, kept by an attacker or another tab
        replay.cookies.set(SESSION_COOKIE, token)
        assert_error(await replay.get(f"{AUTH}/me"), 401, "not_authenticated")


async def test_logout_signs_out_every_device(app):
    async with client_for(app) as laptop, client_for(app) as phone:
        await register(laptop)
        await phone.post(f"{AUTH}/login", json={"username": "mintu", "password": PASSWORD})
        assert (await phone.get(f"{AUTH}/me")).status_code == 200
        await laptop.post(f"{AUTH}/logout")
        assert_error(await phone.get(f"{AUTH}/me"), 401, "not_authenticated")


async def test_login_right_after_logout_works(app):
    async with client_for(app) as c:
        await register(c)
        await c.post(f"{AUTH}/logout")
        response = await c.post(f"{AUTH}/login", json={"username": "mintu", "password": PASSWORD})
        assert response.status_code == 200
        assert (await c.get(f"{AUTH}/me")).status_code == 200  # same second as the logout


async def test_logout_without_a_valid_cookie_is_still_204(app, store):
    async with client_for(app) as c:
        await register(c)
    async with client_for(app) as c:
        response = await c.post(f"{AUTH}/logout")
        assert response.status_code == 204
        _assert_cookie_cleared(response)
        c.cookies.set(SESSION_COOKIE, "garbage")
        assert (await c.post(f"{AUTH}/logout")).status_code == 204
    assert (await _user(store)).tokens_valid_after is None


# --- cross-site protection ------------------------------------------------------------


@pytest.mark.parametrize("path", ["register", "login", "logout"])
async def test_cross_site_auth_posts_are_refused(client, store, path):
    response = await client.post(
        f"{AUTH}/{path}",
        json={"username": "mintu", "password": PASSWORD},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    )
    assert_error(response, 403, "origin_check_failed")
    assert "set-cookie" not in response.headers
    assert await _user(store) is None


async def test_same_origin_browser_login_passes(client):
    response = await client.post(
        f"{AUTH}/register",
        json={"username": "mintu", "password": PASSWORD},
        headers={"Sec-Fetch-Site": "same-origin", "Origin": "https://test"},
    )
    assert response.status_code == 201


# --- invite code (ADR-005 §3.3) ---

INVITE = "invite-code-for-api-tests"


@pytest_asyncio.fixture
async def closed_client(store):
    runtime = dataclasses.replace(
        make_runtime(store),
        auth_service=AuthService(store.uow_factory, bcrypt_rounds=TEST_BCRYPT_ROUNDS, invite_code=INVITE),
    )
    async with client_for(create_app(Settings(), runtime=runtime)) as c:
        yield c


@pytest.mark.parametrize("extra", [{}, {"invite_code": None}, {"invite_code": "wrong"}, {"invite_code": ""}])
async def test_register_without_the_right_code_is_403(closed_client, store, extra):
    response = await closed_client.post(
        f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD, **extra}
    )
    error = assert_error(response, 403, "invalid_invite_code")
    assert INVITE not in error["message"]
    assert "set-cookie" not in response.headers
    async with store.uow_factory() as uow:
        assert await uow.users.get_by_username(username="mintu") is None


async def test_register_with_the_code_is_201_and_logs_in(closed_client):
    response = await closed_client.post(
        f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD, "invite_code": INVITE}
    )
    assert response.status_code == 201, response.text
    assert (await closed_client.get(f"{AUTH}/me")).json()["username"] == "mintu"


async def test_invite_code_comes_before_the_account_rules(closed_client):
    response = await closed_client.post(
        f"{AUTH}/register", json={"username": "bad name", "password": "x", "invite_code": "nope"}
    )
    assert_error(response, 403, "invalid_invite_code")


async def test_login_ignores_the_invite_code(closed_client):
    await closed_client.post(
        f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD, "invite_code": INVITE}
    )
    for extra in ({}, {"invite_code": "wrong"}):
        response = await closed_client.post(
            f"{AUTH}/login", json={"username": "mintu", "password": PASSWORD, **extra}
        )
        assert response.status_code == 200, response.text


async def test_open_server_ignores_an_invite_code(client):
    response = await client.post(
        f"{AUTH}/register", json={"username": "mintu", "password": PASSWORD, "invite_code": "x"}
    )
    assert response.status_code == 201
