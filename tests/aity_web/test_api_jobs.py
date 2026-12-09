"""Job routes over HTTP (ADR-006 §4.8, §4.9, §4.10): submit, poll, cancel, blocked deletes, retry."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
import pytest_asyncio

import aity_web.services.analysis_service as svc
from _api_fixtures import assert_error, client_for, make_runtime, register
from _catalog_fixtures import INACTIVE_OLLAMA_MODEL, catalog_with_inactive_builtin_model
from _service_fixtures import StepClock
from aity_web.api import create_app
from aity_web.api.settings import Settings
from aity_web.llm.registry import LLMProviderRegistry
from aity_web.repositories.memory import InMemoryStore
from aity_web.services.jobs import JobRunner, new_job_id
from test_analysis_jobs import BROKEN, Gate
from test_analysis_service import FakeGemini, FakeOllama, FakeShim, TRACK, _resp

pytestmark = pytest.mark.asyncio

GEMINI = {"provider": "gemini", "model": "gemini-3.5-flash-lite"}
BUILTIN = {"provider": "ollama", "model": "qwen3.5:4b"}
API = "/api/v1"


@pytest.fixture(autouse=True)
def no_ecologits(monkeypatch):
    monkeypatch.setattr(svc, "init_ecologits", lambda: None)


class App:
    """An app on the fakes, a logged-in client, a session and two documents."""

    async def start(self):
        self.gem, self.oll = FakeGemini(_resp()), FakeOllama(_resp())
        registry = LLMProviderRegistry(catalog_with_inactive_builtin_model(), pinned={"ollama": "qwen3.5:4b"})
        registry.register(FakeGemini, factory=lambda: self.gem)
        registry.register(FakeOllama, factory=lambda: self.oll)
        self.runner = JobRunner()
        self.runtime = make_runtime(
            InMemoryStore(clock=StepClock()), providers=registry, runner=self.runner,
            shim=FakeShim([], TRACK),
        )
        self.app = create_app(Settings(), runtime=self.runtime)
        self.client = client_for(self.app)
        await register(self.client)
        r = await self.client.post(f"{API}/apikeys", json={"provider": "gemini", "api_key": "AIza-key-1"})
        assert r.status_code == 200, r.text
        self.sid = (await self.client.post(f"{API}/sessions", json={"name": "SMS pilot"})).json()["id"]
        self.doc_a = await self.upload("a.txt", b"First paper text.")
        self.doc_b = await self.upload("b.txt", b"Second paper text.")
        return self

    async def upload(self, name, data, sid=None):
        r = await self.client.post(
            f"{API}/sessions/{sid or self.sid}/documents", files={"file": (name, data, "text/plain")}
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    async def submit(self, target=GEMINI, doc=None, sid=None):
        return await self.client.post(
            f"{API}/sessions/{sid or self.sid}/analyses",
            json={"document_id": doc or self.doc_a, **target},
        )

    async def job(self, jid):
        return await self.client.get(f"{API}/jobs/{jid}")

    async def done(self, jid):
        await self.runner.wait_idle()
        r = await self.job(jid)
        assert r.status_code == 200, r.text
        return r.json()

    async def close(self):
        await self.runner.shutdown(wait_s=0)
        await self.client.aclose()


@pytest_asyncio.fixture
async def app():
    a = await App().start()
    yield a
    await a.close()


def assert_queued_error(response, job_ids):
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "has_queued_jobs" and error["message"]
    assert sorted(error["job_ids"]) == sorted(job_ids)


# --- submit and poll ---


async def test_submit_answers_202_with_location_and_poll_reaches_the_result(app):
    r = await app.submit()
    assert r.status_code == 202, r.text
    job = r.json()
    assert r.headers["location"] == f"{API}/jobs/{job['id']}"
    assert job["kind"] == "analysis" and job["session_id"] == app.sid
    assert job["input_ids"] == [app.doc_a] and job["retry_of"] is None
    assert job["status"] == "running" and job["queue_position"] is None  # cloud: runs at once
    done = await app.done(job["id"])
    assert done["status"] == "finished" and done["result_status"] == "ok" and done["error"] is None
    result = await app.client.get(f"{API}/analyses/{done['result_id']}")
    assert result.status_code == 200 and result.json()["status"] == "ok"


async def test_builtin_jobs_show_queue_positions(app):
    gate = Gate(app.oll)
    first = (await app.submit(BUILTIN)).json()
    second = (await app.submit(BUILTIN, doc=app.doc_b)).json()
    await gate.entered.wait()
    assert (await app.job(first["id"])).json()["status"] == "running"
    polled = (await app.job(second["id"])).json()
    assert polled["status"] == "queued" and polled["queue_position"] == 1
    listed = (await app.client.get(f"{API}/sessions/{app.sid}/jobs")).json()
    assert [j["id"] for j in listed] == [second["id"], first["id"]]
    gate.release()
    assert (await app.done(second["id"]))["result_status"] == "ok"


async def test_a_job_that_cannot_write_its_row_is_failed_with_its_code(app):
    gate = Gate(app.oll)
    await app.submit(BUILTIN, doc=app.doc_b)
    await gate.entered.wait()
    job = (await app.submit(BUILTIN)).json()
    path = app.runtime.storage.root
    for f in path.rglob("*.txt"):
        if app.doc_a in f.name:
            f.write_text("edited on disk", encoding="utf-8")
    gate.release()
    done = await app.done(job["id"])
    assert done["status"] == "failed" and done["result_id"] is None
    assert done["error"]["code"] == "document_text_error" and done["error"]["message"]


# --- unknown, lost and other users' jobs ---


async def test_unknown_lost_and_foreign_jobs(app):
    assert_error(await app.job(uuid4()), 404, "job_not_found")
    assert_error(await app.job(new_job_id()), 404, "job_not_found")
    assert_error(await app.job(new_job_id(now_ms=1_000)), 410, "job_lost")
    assert_error(await app.client.delete(f"{API}/jobs/{new_job_id(now_ms=1_000)}"), 410, "job_lost")
    assert (await app.job("not-a-uuid")).status_code == 422

    jid = (await app.submit()).json()["id"]
    async with client_for(app.app) as bob:
        await register(bob, "bob")
        assert_error(await bob.get(f"{API}/jobs/{jid}"), 404, "job_not_found")
        assert_error(await bob.delete(f"{API}/jobs/{jid}"), 404, "job_not_found")
        assert_error(await bob.get(f"{API}/sessions/{app.sid}/jobs"), 404, "not_found")


async def test_jobs_need_a_login(app):
    async with client_for(app.app) as anonymous:
        assert_error(await anonymous.get(f"{API}/jobs/{uuid4()}"), 401, "not_authenticated")
        r = await anonymous.post(f"{API}/sessions/{app.sid}/analyses", json={"document_id": app.doc_a, **GEMINI})
        assert_error(r, 401, "not_authenticated")


# --- refused at submit ---


async def test_submit_errors(app):
    other_sid = (await app.client.post(f"{API}/sessions", json={"name": "Other"})).json()["id"]
    assert_error(await app.submit(sid=other_sid), 404, "not_found")  # document of another session
    assert_error(await app.submit(sid=str(uuid4())), 404, "not_found")
    assert_error(await app.submit(doc=str(uuid4())), 404, "not_found")
    assert_error(await app.submit({"provider": "gemini", "model": "no-such-model"}), 422, "unknown_model")
    error = assert_error(await app.submit({"provider": "ollama", "model": INACTIVE_OLLAMA_MODEL}), 422, "model_not_active")
    assert "qwen3.5:4b" in error["message"]
    r = await app.client.post(f"{API}/sessions/{app.sid}/analyses",
                              json={"document_id": app.doc_a, **GEMINI, "prompt_variant": "x"})
    assert_error(r, 422, "validation_error")
    assert (await app.client.delete(f"{API}/apikeys/gemini")).status_code == 204
    assert_error(await app.submit(), 422, "missing_api_key")
    assert len(app.runner.store) == 0 and app.gem.calls == []


async def test_duplicate_and_cap(app):
    gate = Gate(app.oll)
    assert (await app.submit(BUILTIN)).status_code == 202
    assert_error(await app.submit(BUILTIN), 409, "duplicate_job")
    assert (await app.submit(BUILTIN, doc=app.doc_b)).status_code == 202
    doc_c = await app.upload("c.txt", b"Third paper text.")
    assert_error(await app.submit(BUILTIN, doc=doc_c), 429, "too_many_jobs")
    assert (await app.submit(GEMINI, doc=doc_c)).status_code == 202  # cloud is not capped
    gate.release()


async def test_shutting_down(app):
    await app.runner.shutdown(wait_s=0)
    assert_error(await app.submit(), 503, "shutting_down")


# --- cancel ---


async def test_cancel_queued_running_and_finished_jobs(app):
    gate = Gate(app.oll)
    running = (await app.submit(BUILTIN)).json()["id"]
    queued = (await app.submit(BUILTIN, doc=app.doc_b)).json()["id"]
    await gate.entered.wait()
    assert_error(await app.client.delete(f"{API}/jobs/{running}"), 409, "job_running")
    r = await app.client.delete(f"{API}/jobs/{queued}")
    assert r.status_code == 204 and r.content == b""
    assert_error(await app.job(queued), 404, "job_not_found")
    gate.release()
    await app.runner.wait_idle()
    assert_error(await app.client.delete(f"{API}/jobs/{running}"), 409, "job_finished")
    assert len(app.oll.calls) == 1


# --- blocked deletes ---


async def test_deletes_blocked_while_jobs_use_the_data(app):
    gate = Gate(app.oll)
    running = (await app.submit(BUILTIN)).json()["id"]
    queued = (await app.submit(BUILTIN, doc=app.doc_b)).json()["id"]
    await gate.entered.wait()

    assert_error(await app.client.delete(f"{API}/sessions/{app.sid}"), 409, "has_running_job")
    assert_error(await app.client.delete(f"{API}/documents/{app.doc_a}"), 409, "has_running_job")
    assert_queued_error(await app.client.delete(f"{API}/documents/{app.doc_b}"), [queued])

    gate.release()
    await app.runner.wait_idle()
    assert (await app.client.delete(f"{API}/documents/{app.doc_b}")).status_code == 204
    assert (await app.client.delete(f"{API}/sessions/{app.sid}")).status_code == 204
    assert running


async def test_api_key_delete_blocked_while_a_job_of_that_provider_waits_or_runs(app):
    gate = Gate(app.gem)
    await app.submit()
    await gate.entered.wait()
    assert_error(await app.client.delete(f"{API}/apikeys/gemini"), 409, "api_key_in_use")
    r = await app.client.post(f"{API}/apikeys", json={"provider": "gemini", "api_key": "AIza-key-2"})
    assert r.status_code == 200  # replacing the key is allowed
    gate.release()
    await app.runner.wait_idle()
    assert (await app.client.delete(f"{API}/apikeys/gemini")).status_code == 204


# --- retry ---


async def test_retry_route_overwrites_a_broken_row(app):
    app.gem.result = BROKEN
    first = await app.done((await app.submit()).json()["id"])
    row = (await app.client.get(f"{API}/analyses/{first['result_id']}")).json()
    assert row["status"] == "failed" and row["failure_kind"] == "invalid_json"

    app.gem.result = _resp()
    r = await app.client.post(f"{API}/analyses/{row['analysis_id']}/retry")
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["retry_of"] == row["analysis_id"] and r.headers["location"] == f"{API}/jobs/{job['id']}"
    done = await app.done(job["id"])
    assert done["result_id"] == row["analysis_id"] and done["result_status"] == "ok"
    rows = (await app.client.get(f"{API}/documents/{app.doc_a}/analyses")).json()
    assert [x["analysis_id"] for x in rows] == [row["analysis_id"]]
    assert rows[0]["status"] == "ok" and rows[0]["failure_kind"] is None

    assert_error(await app.client.post(f"{API}/analyses/{row['analysis_id']}/retry"), 409, "not_retryable")
    assert_error(await app.client.post(f"{API}/analyses/{uuid4()}/retry"), 404, "not_found")


async def test_retried_row_cannot_be_deleted_while_its_retry_waits(app):
    app.oll.result = BROKEN
    first = await app.done((await app.submit(BUILTIN)).json()["id"])
    app.oll.result = _resp()
    gate = Gate(app.oll)
    await app.submit(BUILTIN, doc=app.doc_b)  # holds the Built-in permit
    await gate.entered.wait()
    retry = (await app.client.post(f"{API}/analyses/{first['result_id']}/retry")).json()
    assert retry["status"] == "queued" and retry["queue_position"] == 1
    assert_error(await app.client.post(f"{API}/analyses/{first['result_id']}/retry"), 409, "duplicate_job")
    assert_queued_error(await app.client.delete(f"{API}/analyses/{first['result_id']}"), [retry["id"]])
    gate.release()
    await app.runner.wait_idle()
    assert (await app.client.delete(f"{API}/analyses/{first['result_id']}")).status_code == 204
