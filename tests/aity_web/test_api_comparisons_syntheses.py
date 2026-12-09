"""Comparison and synthesis routes over HTTP (ADR-010 §4.1, §4.10): submit, poll, read, list,
retry, delete, the new 422 codes and the cascade from input deletes.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio

from _api_fixtures import assert_error, register
from _catalog_fixtures import INACTIVE_OLLAMA_MODEL
from test_analysis_jobs import Gate
from test_analysis_service import _resp
from test_api_jobs import API, BUILTIN, GEMINI, App, no_ecologits  # noqa: F401 (autouse fixture)
from test_comparison_synthesis_services import BROKEN, CMP, SYN

pytestmark = pytest.mark.asyncio


class ResultsApp(App):
    """App with three documents, an ok analysis of each and a failed one of the first."""

    async def start(self):
        await super().start()
        self.doc_c = await self.upload("c.txt", b"Third paper text.")
        self.a = await self.analyse(self.doc_a)
        self.b = await self.analyse(self.doc_b)
        self.c = await self.analyse(self.doc_c)
        self.gem.result = BROKEN
        self.failed = (await self.done((await self.submit(doc=self.doc_a)).json()["id"]))["result_id"]
        self.gem.result = _resp(CMP)
        return self

    async def analyse(self, doc):
        """An ok analysis of doc, whatever the fake answers for comparisons."""
        before, self.gem.result = self.gem.result, _resp()
        done = await self.done((await self.submit(doc=doc)).json()["id"])
        self.gem.result = before
        return done["result_id"]

    async def compare(self, ids=None, target=GEMINI, sid=None):
        return await self.client.post(
            f"{API}/sessions/{sid or self.sid}/comparisons",
            json={"analysis_ids": ids or [self.a, self.b], **target},
        )

    async def synthesise(self, ids=None, target=GEMINI):
        return await self.client.post(
            f"{API}/sessions/{self.sid}/syntheses",
            json={"analysis_ids": ids or [self.a, self.b, self.c], **target},
        )

    async def finished(self, response):
        assert response.status_code == 202, response.text
        return await self.done(response.json()["id"])


@pytest_asyncio.fixture
async def app():
    a = await ResultsApp().start()
    yield a
    await a.close()


# --- comparisons ---


async def test_comparison_submit_poll_and_read(app):
    r = await app.compare()
    job = r.json()
    assert r.headers["location"] == f"{API}/jobs/{job['id']}"
    assert job["kind"] == "comparison" and job["input_ids"] == [app.a, app.b]
    done = await app.finished(r)
    assert done["status"] == "finished" and done["result_status"] == "ok"

    body = (await app.client.get(f"{API}/comparisons/{done['result_id']}")).json()
    assert body["comparison_id"] == done["result_id"] and body["status"] == "ok"
    assert body["prompt_variant"] == "default_comparison" and body["same_document"] is False
    assert body["payload"]["shared_keywords"] == ["qiskit", "cirq"]
    assert [i["label"] for i in body["inputs"]] == ["A", "B"]
    first = body["inputs"][0]
    assert first["analysis_id"] == app.a and first["document_id"] == app.doc_a
    assert first["document_name"] == "a.txt" and first["missing"] is False
    assert first["summary"] and first["keywords"] and first["topics"]
    assert set(body["sustainability"]) == {
        "more_energy", "more_co2e", "energy_difference_kwh", "co2e_difference_kg", "no_estimate_inputs"}
    assert "user_id" not in body

    listed = (await app.client.get(f"{API}/sessions/{app.sid}/comparisons")).json()
    assert listed == [body]


async def test_two_analyses_of_one_document_have_same_document(app):
    again = await app.analyse(app.doc_a)
    done = await app.finished(await app.compare([app.a, again]))
    body = (await app.client.get(f"{API}/comparisons/{done['result_id']}")).json()
    assert body["same_document"] is True


@pytest.mark.parametrize("ids", [
    lambda a: [a.a],
    lambda a: [a.a, a.a],
    lambda a: [a.a, a.b, a.c],
    lambda a: ["not-a-uuid", a.b],
])
async def test_comparison_body_is_validated(app, ids):
    assert_error(await app.compare(ids(app)), 422, "validation_error")


async def test_comparison_submit_errors(app):
    err = assert_error(await app.compare([app.failed, app.b]), 422, "input_not_ok")
    assert "input A" in err["message"]
    assert_error(await app.compare([app.a, str(uuid4())]), 404, "not_found")
    assert_error(await app.compare(sid=str(uuid4())), 404, "not_found")
    assert_error(await app.compare(target={"provider": "gemini", "model": "nope"}), 422, "unknown_model")
    assert_error(await app.compare(target={"provider": "ollama", "model": INACTIVE_OLLAMA_MODEL}), 422, "model_not_active")
    gate = Gate(app.oll)
    app.oll.result = _resp(CMP)
    assert (await app.compare(target=BUILTIN)).status_code == 202
    assert_error(await app.compare([app.b, app.a], target=BUILTIN), 409, "duplicate_job")
    gate.release()
    await app.runner.wait_idle()
    assert (await app.client.delete(f"{API}/apikeys/gemini")).status_code == 204
    assert_error(await app.compare(), 422, "missing_api_key")


async def test_another_users_comparison_is_not_found(app):
    done = await app.finished(await app.compare())
    app.client.cookies.clear()
    await register(app.client, "bob")
    for method, url in (("GET", f"{API}/comparisons/{done['result_id']}"),
                        ("DELETE", f"{API}/comparisons/{done['result_id']}"),
                        ("POST", f"{API}/comparisons/{done['result_id']}/retry"),
                        ("GET", f"{API}/sessions/{app.sid}/comparisons")):
        assert_error(await app.client.request(method, url), 404, "not_found")


async def test_comparison_retry_and_delete(app):
    app.gem.result = BROKEN
    done = await app.finished(await app.compare())
    cid = done["result_id"]
    body = (await app.client.get(f"{API}/comparisons/{cid}")).json()
    assert body["status"] == "failed" and body["failure_kind"] == "invalid_json" and body["payload"] is None

    app.gem.result = _resp(CMP)
    r = await app.client.post(f"{API}/comparisons/{cid}/retry")
    assert r.json()["retry_of"] == cid
    retried = await app.finished(r)
    assert retried["result_id"] == cid and retried["result_status"] == "ok"
    assert_error(await app.client.post(f"{API}/comparisons/{cid}/retry"), 409, "not_retryable")

    assert (await app.client.delete(f"{API}/comparisons/{cid}")).status_code == 204
    assert_error(await app.client.get(f"{API}/comparisons/{cid}"), 404, "not_found")


# --- syntheses ---


async def test_synthesis_submit_poll_and_read(app):
    app.gem.result = _resp(SYN)
    r = await app.synthesise()
    assert r.json()["kind"] == "synthesis"
    done = await app.finished(r)
    body = (await app.client.get(f"{API}/syntheses/{done['result_id']}")).json()
    assert body["synthesis_id"] == done["result_id"] and body["status"] == "ok"
    assert [i["label"] for i in body["inputs"]] == ["1", "2", "3"]
    assert [i["analysis_id"] for i in body["inputs"]] == [app.a, app.b, app.c]
    assert set(body["sustainability"]) == {"energy_kwh", "co2e_kg", "no_estimate_inputs", "sources"}
    assert "same_document" not in body
    assert (await app.client.get(f"{API}/sessions/{app.sid}/syntheses")).json() == [body]


@pytest.mark.parametrize("ids", [
    lambda a: [a.a],
    lambda a: [a.a, a.b, a.a],
    lambda a: [str(uuid4()) for _ in range(6)],
])
async def test_synthesis_body_is_validated(app, ids):
    assert_error(await app.synthesise(ids(app)), 422, "validation_error")


async def test_synthesis_input_errors(app):
    again = await app.analyse(app.doc_b)
    err = assert_error(await app.synthesise([app.a, app.b, again]), 422, "duplicate_document_input")
    assert "inputs 2 and 3" in err["message"]
    err = assert_error(await app.synthesise([app.b, app.failed]), 422, "input_not_ok")
    assert "input 2" in err["message"]


async def test_synthesis_retry_and_delete(app):
    app.gem.result = _resp(SYN, finish="length")
    done = await app.finished(await app.synthesise())
    yid = done["result_id"]
    assert (await app.client.get(f"{API}/syntheses/{yid}")).json()["failure_kind"] == "length"
    app.gem.result = _resp(SYN)
    retried = await app.finished(await app.client.post(f"{API}/syntheses/{yid}/retry"))
    assert retried["result_id"] == yid and retried["result_status"] == "ok"
    assert (await app.client.delete(f"{API}/syntheses/{yid}")).status_code == 204
    assert (await app.client.get(f"{API}/sessions/{app.sid}/syntheses")).json() == []


# --- jobs and deletes ---


async def test_input_deletes_are_blocked_by_a_waiting_job_then_cascade(app):
    gate = Gate(app.oll)
    app.oll.result = _resp(CMP)
    job = (await app.compare(target=BUILTIN)).json()
    r = await app.client.delete(f"{API}/analyses/{app.a}")
    assert r.status_code == 409 and r.json()["error"]["code"] in ("has_running_job", "has_queued_jobs")
    r = await app.client.delete(f"{API}/documents/{app.doc_b}")
    assert r.status_code == 409
    gate.release()
    done = await app.done(job["id"])
    app.gem.result = _resp(SYN)
    await app.finished(await app.synthesise([app.b, app.c]))

    assert (await app.client.delete(f"{API}/analyses/{app.a}")).status_code == 204
    assert_error(await app.client.get(f"{API}/comparisons/{done['result_id']}"), 404, "not_found")
    assert len((await app.client.get(f"{API}/sessions/{app.sid}/syntheses")).json()) == 1
    assert (await app.client.delete(f"{API}/documents/{app.doc_c}")).status_code == 204
    assert (await app.client.get(f"{API}/sessions/{app.sid}/syntheses")).json() == []


async def test_session_jobs_list_all_three_kinds(app):
    await app.finished(await app.compare())
    app.gem.result = _resp(SYN)
    await app.finished(await app.synthesise())
    kinds = [j["kind"] for j in (await app.client.get(f"{API}/sessions/{app.sid}/jobs")).json()]
    assert kinds[:2] == ["synthesis", "comparison"] and set(kinds[2:]) == {"analysis"}
