"""Sessions over HTTP: create, list with document counts, read, update and delete."""

from __future__ import annotations

from uuid import uuid4

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.repositories.memory import InMemoryStore

from _api_fixtures import assert_error, client_for, make_runtime, register
from _service_fixtures import StepClock

pytestmark = pytest.mark.asyncio

TXT = ("notes.txt", b"Quantum software libraries.", "text/plain")


@pytest.fixture
def runtime():
    return make_runtime(InMemoryStore(clock=StepClock()))


@pytest.fixture
def app(runtime):
    return create_app(Settings(), runtime=runtime)


async def _create(client, name="SMS pilot", **extra) -> dict:
    response = await client.post("/api/v1/sessions", json={"name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def test_create_and_read(app):
    async with client_for(app) as client:
        await register(client)
        created = await _create(client, "  SMS pilot ", description="  ")
        assert set(created) == {"id", "name", "description", "document_count", "created_at", "updated_at"}
        assert created["name"] == "SMS pilot" and created["description"] is None
        assert created["document_count"] == 0
        response = await client.get(f"/api/v1/sessions/{created['id']}")
        assert response.status_code == 200 and response.json() == created


async def test_create_validates_the_body(app):
    async with client_for(app) as client:
        await register(client)
        assert_error(await client.post("/api/v1/sessions", json={"name": ""}), 422, "validation_error")
        assert_error(await client.post("/api/v1/sessions", json={}), 422, "validation_error")
        response = await client.post(
            "/api/v1/sessions", json={"name": "x", "prompt_variant": "evil"}
        )
        assert_error(response, 422, "validation_error")


async def test_list_newest_first_with_counts_and_paging(app):
    async with client_for(app) as client:
        await register(client)
        first = await _create(client, "first")
        second = await _create(client, "second")
        response = await client.post(f"/api/v1/sessions/{first['id']}/documents", files={"file": TXT})
        assert response.status_code == 201
        listed = (await client.get("/api/v1/sessions")).json()
        # the upload touched "first", so it is now the most recently changed
        assert [(s["name"], s["document_count"]) for s in listed] == [("first", 1), ("second", 0)]
        page = (await client.get("/api/v1/sessions", params={"limit": 1, "offset": 1})).json()
        assert [s["id"] for s in page] == [second["id"]]
        assert (await client.get(f"/api/v1/sessions/{first['id']}")).json()["document_count"] == 1
        for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
            assert_error(await client.get("/api/v1/sessions", params=params), 422, "validation_error")


async def test_update_changes_only_what_was_sent(app):
    async with client_for(app) as client:
        await register(client)
        sid = (await _create(client, "old", description="notes"))["id"]
        url = f"/api/v1/sessions/{sid}"

        body = (await client.patch(url, json={"name": "new"})).json()
        assert (body["name"], body["description"]) == ("new", "notes")
        body = (await client.patch(url, json={"description": None})).json()
        assert (body["name"], body["description"]) == ("new", None)
        body = (await client.patch(url, json={})).json()
        assert body["name"] == "new"

        assert_error(await client.patch(url, json={"name": None}), 422, "validation_error")
        assert_error(await client.patch(url, json={"extra": 1}), 422, "validation_error")


async def test_delete_removes_documents_and_files(app, runtime):
    async with client_for(app) as client:
        await register(client)
        sid = (await _create(client))["id"]
        response = await client.post(f"/api/v1/sessions/{sid}/documents", files={"file": TXT})
        assert response.status_code == 201
        assert list(runtime.storage.root.rglob("*.txt"))

        response = await client.delete(f"/api/v1/sessions/{sid}")
        assert response.status_code == 204 and response.content == b""
        assert_error(await client.get(f"/api/v1/sessions/{sid}"), 404, "not_found")
        assert_error(await client.delete(f"/api/v1/sessions/{sid}"), 404, "not_found")
        assert not list(runtime.storage.root.rglob("*.txt"))


async def test_other_users_session_looks_missing(app):
    async with client_for(app) as alice, client_for(app) as bob:
        await register(alice, "alice")
        await register(bob, "bob")
        sid = (await _create(alice))["id"]
        for url in (f"/api/v1/sessions/{sid}", f"/api/v1/sessions/{uuid4()}"):
            assert_error(await bob.get(url), 404, "not_found")
            assert_error(await bob.patch(url, json={"name": "mine"}), 404, "not_found")
            assert_error(await bob.delete(url), 404, "not_found")
        assert (await bob.get("/api/v1/sessions")).json() == []
        assert (await alice.get(f"/api/v1/sessions/{sid}")).json()["name"] == "SMS pilot"


async def test_bad_id_and_login_required(app):
    async with client_for(app) as client:
        assert_error(await client.get("/api/v1/sessions"), 401, "not_authenticated")
        assert_error(await client.post("/api/v1/sessions", json={"name": "x"}), 401, "not_authenticated")
        await register(client)
        assert_error(await client.get("/api/v1/sessions/not-a-uuid"), 422, "validation_error")
