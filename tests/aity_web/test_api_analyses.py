"""Stored analyses over HTTP: read, list per session and document, delete."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.repositories.memory import InMemoryStore

from _api_fixtures import assert_error, client_for, make_runtime, register
from _service_fixtures import StepClock
from test_repository_contract import T0, build_analysis

pytestmark = pytest.mark.asyncio

TXT = ("notes.txt", b"Quantum software libraries.", "text/plain")


class World:
    """Alice with one session, one document and two analyses (ok, then failed)."""

    def __init__(self) -> None:
        self.store = InMemoryStore(clock=StepClock())
        self.app = create_app(Settings(), runtime=make_runtime(self.store))

    async def setup(self, alice, bob) -> None:
        self.alice_id = UUID((await register(alice, "alice"))["id"])
        await register(bob, "bob")
        self.sid = (await alice.post("/api/v1/sessions", json={"name": "s"})).json()["id"]
        response = await alice.post(f"/api/v1/sessions/{self.sid}/documents", files={"file": TXT})
        self.did = response.json()["id"]
        async with self.store.uow_factory() as uow:  # analyses are written by jobs (group D)
            doc = await uow.documents.get(user_id=self.alice_id, document_id=UUID(self.did))
            self.ok = build_analysis(doc, created_at=T0)
            self.failed = build_analysis(
                doc, created_at=T0.replace(hour=11), status="failed", payload=None,
                token_usage=None, error="The provider did not answer in time.",
                failure_kind="other",
            )
            for result in (self.ok, self.failed):
                await uow.analyses.add(user_id=self.alice_id, result=result)
            await uow.commit()


@pytest.fixture
def world():
    return World()


async def test_get_and_lists_newest_first(world):
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        await world.setup(alice, bob)
        body = (await alice.get(f"/api/v1/analyses/{world.ok.analysis_id}")).json()
        assert body["analysis_id"] == str(world.ok.analysis_id)
        assert body["status"] == "ok" and body["payload"]["summary"] == "A short summary."
        assert "user_id" not in body and "content_hash" not in body and "cache_hit" not in body
        assert (body["used_words"], body["truncated"], body["truncation_warning"]) == (None, False, None)

        expected = [str(world.failed.analysis_id), str(world.ok.analysis_id)]
        for url in (f"/api/v1/sessions/{world.sid}/analyses", f"/api/v1/documents/{world.did}/analyses"):
            listed = (await alice.get(url)).json()
            assert [a["analysis_id"] for a in listed] == expected
        assert listed[0]["status"] == "failed" and listed[0]["payload"] is None
        assert listed[0]["error"] == "The provider did not answer in time."


async def test_truncated_row_shows_its_words_and_warning(world):
    """ADR-007: the UI shows truncation_warning; used_words is the number of words sent."""
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        await world.setup(alice, bob)
        async with world.store.uow_factory() as uow:
            doc = await uow.documents.get(user_id=world.alice_id, document_id=UUID(world.did))
            cut = build_analysis(doc, created_at=T0.replace(hour=12), used_words=5000,
                                 truncated=True, truncation_warning="Only the first 5,000 ...")
            await uow.analyses.add(user_id=world.alice_id, result=cut)
            await uow.commit()
        body = (await alice.get(f"/api/v1/analyses/{cut.analysis_id}")).json()
        assert body["used_words"] == 5000 and body["truncated"] is True
        assert body["truncation_warning"] == "Only the first 5,000 ..."


async def test_delete_one(world):
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        await world.setup(alice, bob)
        url = f"/api/v1/analyses/{world.failed.analysis_id}"
        response = await alice.delete(url)
        assert response.status_code == 204 and response.content == b""
        assert_error(await alice.get(url), 404, "not_found")
        assert_error(await alice.delete(url), 404, "not_found")
        listed = (await alice.get(f"/api/v1/sessions/{world.sid}/analyses")).json()
        assert [a["analysis_id"] for a in listed] == [str(world.ok.analysis_id)]


async def test_deleting_the_document_deletes_its_analyses(world):
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        await world.setup(alice, bob)
        assert (await alice.delete(f"/api/v1/documents/{world.did}")).status_code == 204
        assert_error(await alice.get(f"/api/v1/analyses/{world.ok.analysis_id}"), 404, "not_found")
        assert (await alice.get(f"/api/v1/sessions/{world.sid}/analyses")).json() == []


async def test_other_users_and_missing_rows_look_the_same(world):
    async with client_for(world.app) as alice, client_for(world.app) as bob:
        await world.setup(alice, bob)
        for caller, ids in ((bob, (world.sid, world.did, world.ok.analysis_id)),
                            (alice, (uuid4(), uuid4(), uuid4()))):
            sid, did, aid = ids
            assert_error(await caller.get(f"/api/v1/sessions/{sid}/analyses"), 404, "not_found")
            assert_error(await caller.get(f"/api/v1/documents/{did}/analyses"), 404, "not_found")
            assert_error(await caller.get(f"/api/v1/analyses/{aid}"), 404, "not_found")
            assert_error(await caller.delete(f"/api/v1/analyses/{aid}"), 404, "not_found")
        assert (await alice.get(f"/api/v1/analyses/{world.ok.analysis_id}")).status_code == 200


async def test_login_required(world):
    async with client_for(world.app) as client:
        assert_error(await client.get(f"/api/v1/analyses/{uuid4()}"), 401, "not_authenticated")
        assert_error(await client.delete(f"/api/v1/analyses/{uuid4()}"), 401, "not_authenticated")
