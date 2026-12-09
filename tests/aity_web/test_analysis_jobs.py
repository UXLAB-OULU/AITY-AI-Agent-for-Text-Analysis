"""Analysis as a job (ADR-006 §4.3, §4.10): submit checks, start-of-job guards, failure_kind, retry."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
import pytest_asyncio

import aity_web.services.analysis_service as svc
from _catalog_fixtures import INACTIVE_OLLAMA_MODEL
from _service_fixtures import add_user
from aity_web.llm.catalog import ModelNotActiveError, UnknownModelError
from aity_web.llm.errors import ProviderError
from aity_web.llm.prompts import RETRY_SUFFIX, render_prompt, with_retry_suffix
from aity_web.models.llm_config import LLMConfig
from aity_web.repositories import NotFoundError
from aity_web.services.analysis_service import AnalysisService, MissingApiKeyError, analyze
from aity_web.services.apikey_service import ApiKeyService
from aity_web.services.document_service import DocumentService
from aity_web.services.jobs import (
    ApiKeyInUseError,
    DuplicateJobError,
    HasQueuedJobsError,
    HasRunningJobError,
    JobRunner,
    NotRetryableError,
    TooManyJobsError,
)
from aity_web.services.session_service import SessionService
from test_analysis_service import GOOD, _resp
from test_repository_contract import build_analysis
from test_run_analysis import World

pytestmark = pytest.mark.asyncio

GEMINI = ("gemini", "gemini-3.5-flash-lite")
BUILTIN = ("ollama", "qwen3.5:4b")
BROKEN = _resp(None, text="not json")


@pytest.fixture(autouse=True)
def no_ecologits(monkeypatch):
    monkeypatch.setattr(svc, "init_ecologits", lambda: None)


class Gate:
    """Makes an adapter wait until released, so jobs can be held queued or running."""

    def __init__(self, adapter) -> None:
        self.adapter, self.event = adapter, asyncio.Event()
        self.entered = asyncio.Event()
        original = adapter.complete

        async def complete(**kw):
            self.entered.set()
            await self.event.wait()
            return await original(**kw)

        adapter.complete = complete

    def release(self) -> None:
        self.event.set()


class JobWorld(World):
    """World from test_run_analysis plus a job runner and job-aware services."""

    def __init__(self, tmp_path, *, limits=None, **kw):
        super().__init__(tmp_path, **kw)
        self.runner = JobRunner(**({"limits": limits} if limits is not None else {}))
        jobs = self.runner.store
        self.apikeys = ApiKeyService(self.store.uow_factory, self.apikeys._cipher, jobs=jobs)
        self.service = AnalysisService(
            self.store.uow_factory, self.storage, self.apikeys, registry=self.registry,
            shim=self.shim, clock=self.clock, runner=self.runner,
        )
        self.sessions = SessionService(self.store.uow_factory, self.storage, jobs=jobs)
        self.documents = DocumentService(self.store.uow_factory, self.storage, jobs=jobs)

    async def submit(self, target=GEMINI, *, user=None, session=None, doc=None):
        return await self.service.submit_analysis(
            user_id=(user or self.alice).id, session_id=(session or self.session).id,
            document_id=(doc or self.doc).id, provider=target[0], model=target[1],
        )

    async def outcome(self, job):
        await self.runner.wait_idle()
        return await self.runner.get(user_id=job.user_id, job_id=job.job_id)

    async def uow_delete(self, attr, **kw):
        """Delete a row behind the services' back (the gap between submit and job start)."""
        async with self.store.uow_factory() as uow:
            await getattr(uow, attr).delete(user_id=self.alice.id, **kw)
            await uow.commit()


@pytest_asyncio.fixture
async def w(tmp_path):
    world = await JobWorld(tmp_path).setup()
    yield world
    await world.runner.shutdown(wait_s=0)


async def queued_world(tmp_path, **kw):
    """Gemini limited to one at a time, so a second gemini job stays queued behind a gated first."""
    world = await JobWorld(tmp_path, limits={"ollama": 1, "gemini": 1}, **kw).setup()
    gate = Gate(world.gem)
    other = await world.documents.upload(
        user_id=world.alice.id, session_id=world.session.id, filename="other.txt", data=b"Other text."
    )
    blocker = await world.submit(doc=other)
    await gate.entered.wait()
    return world, gate, blocker


# --- failure_kind from analyze() ---


@pytest.mark.parametrize("response, kind", [
    (_resp(None, text="not json"), "invalid_json"),
    (_resp({"summary": "s", "keywords": []}), "schema_mismatch"),
    (_resp(finish="length"), "length"),
    (_resp(finish="content_filter"), "other"),
    (ProviderError("rate_limit", "gemini", status_code=429), "other"),
    (RuntimeError("boom"), "other"),
])
async def test_analyze_classifies_failures(tmp_path, response, kind):
    world = World(tmp_path, gemini=response)
    out = await analyze("Some text.", LLMConfig(provider="gemini", model=GEMINI[1]), "k",
                        registry=world.registry)
    assert out.status == "failed" and out.failure_kind == kind


async def test_ok_and_partial_outcomes_have_no_failure_kind(tmp_path):
    for response in (_resp(), _resp({**GOOD, "keywords": ["a", "b"]})):
        world = World(tmp_path, gemini=response)
        out = await analyze("Text.", LLMConfig(provider="gemini", model=GEMINI[1]), "k",
                            registry=world.registry)
        assert out.status in ("ok", "partial") and out.failure_kind is None


# --- the retry suffix ---


async def test_with_retry_suffix_appends_once():
    prompt = render_prompt("default_analysis", "A document.")
    once = with_retry_suffix(prompt)
    assert once.system_prompt.endswith(RETRY_SUFFIX)
    assert once.system_prompt.startswith(prompt.system_prompt)
    assert with_retry_suffix(once) == once
    assert once.messages == prompt.messages and once.variant == prompt.variant


async def test_retry_call_differs_only_in_the_system_prompt(tmp_path):
    world = World(tmp_path)
    config = LLMConfig(provider="gemini", model=GEMINI[1])
    await analyze("Text.", config, "k", registry=world.registry)
    await analyze("Text.", config, "k", registry=world.registry, retry=True)
    first, retry = world.gem.calls
    assert retry["system_prompt"] == first["system_prompt"] + "\n\n" + RETRY_SUFFIX
    assert {k: v for k, v in retry.items() if k != "system_prompt"} == \
        {k: v for k, v in first.items() if k != "system_prompt"}  # same token limit and options


# --- submit and run ---


async def test_submit_runs_the_analysis_and_stores_the_row(w):
    job = await w.submit()
    assert job.kind == "analysis" and job.input_ids == (w.doc.id,) and job.document_ids == (w.doc.id,)
    done = await w.outcome(job)
    assert done.status == "finished" and done.result_status == "ok"
    (row,) = await w.stored()
    assert row.analysis_id == done.result_id and row.document_id == w.doc.id
    assert w.gem.calls[0]["api_key"] == "sk-test-123"


async def test_builtin_job_uses_the_shim_and_no_key(w):
    done = await w.outcome(await w.submit(BUILTIN))
    assert done.result_status == "ok" and w.events == ["start", "stop"]
    assert w.oll.calls[0]["api_key"] is None


async def test_a_failed_llm_call_is_a_finished_job_with_a_failed_row(tmp_path):
    w = await JobWorld(tmp_path, gemini=BROKEN).setup()
    done = await w.outcome(await w.submit())
    assert done.status == "finished" and done.result_status == "failed"
    (row,) = await w.stored()
    assert row.failure_kind == "invalid_json"


async def test_submit_refuses_before_anything_is_queued(w):
    other_session = await w.sessions.create(user_id=w.alice.id, name="Other")
    cases = [
        (NotFoundError, dict(user=w.bob)),                       # another user's session
        (NotFoundError, dict(session=other_session)),           # document of another session
        (UnknownModelError, dict(target=("gemini", "no-such-model"))),
    ]
    for exc, kw in cases:
        with pytest.raises(exc):
            await w.submit(**kw)
    with pytest.raises(NotFoundError):
        await w.service.submit_analysis(user_id=w.alice.id, session_id=w.session.id,
                                        document_id=uuid4(), provider="gemini", model=GEMINI[1])
    await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    with pytest.raises(MissingApiKeyError):
        await w.submit()
    assert len(w.runner.store) == 0 and w.gem.calls == []


async def test_inactive_builtin_model_is_refused_at_submit(tmp_path):
    w = await JobWorld(tmp_path, pinned={"ollama": "qwen3.5:4b"}).setup()
    with pytest.raises(ModelNotActiveError):
        await w.submit(("ollama", INACTIVE_OLLAMA_MODEL))
    assert len(w.runner.store) == 0


async def test_duplicate_and_cap_at_submit(tmp_path):
    w = await JobWorld(tmp_path).setup()
    gate = Gate(w.oll)
    await w.submit(BUILTIN)
    with pytest.raises(DuplicateJobError):
        await w.submit(BUILTIN)
    other = await w.documents.upload(user_id=w.alice.id, session_id=w.session.id,
                                     filename="b.txt", data=b"Second text.")
    third = await w.documents.upload(user_id=w.alice.id, session_id=w.session.id,
                                     filename="c.txt", data=b"Third text.")
    await w.submit(BUILTIN, doc=other)
    with pytest.raises(TooManyJobsError):
        await w.submit(BUILTIN, doc=third)
    await w.submit(GEMINI, doc=third)  # cloud is not capped
    gate.release()
    await w.runner.wait_idle()


async def test_submit_without_a_runner_is_a_programming_error(tmp_path):
    world = await World(tmp_path).setup()
    with pytest.raises(RuntimeError):
        await world.service.submit_analysis(
            user_id=world.alice.id, session_id=world.session.id, document_id=world.doc.id,
            provider="gemini", model=GEMINI[1],
        )


# --- start-of-job guards ---


async def test_document_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await queued_world(tmp_path)
    job = await w.submit()
    await w.uow_delete("documents", document_id=w.doc.id)
    gate.release()
    done = await w.outcome(job)
    assert done.status == "failed" and done.error.code == "document_gone" and done.result_id is None


async def test_session_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await queued_world(tmp_path)
    job = await w.submit()
    await w.uow_delete("sessions", session_id=w.session.id)
    gate.release()
    assert (await w.outcome(job)).error.code == "session_gone"


async def test_key_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await queued_world(tmp_path)
    job = await w.submit()
    async with w.store.uow_factory() as uow:
        await uow.credentials.delete(user_id=w.alice.id, provider="gemini")
        await uow.commit()
    gate.release()
    assert (await w.outcome(job)).error.code == "missing_api_key"


async def test_unreadable_text_and_key_fail_the_job(tmp_path):
    w = await JobWorld(tmp_path).setup()
    (w.storage.root / w.doc.text_path).write_text("changed on disk", encoding="utf-8")
    assert (await w.outcome(await w.submit())).error.code == "document_text_error"

    w = await JobWorld(tmp_path / "2").setup()
    async with w.store.uow_factory() as uow:
        row = await uow.credentials.get(user_id=w.alice.id, provider="gemini")
        await uow.credentials.upsert(user_id=w.alice.id, provider="gemini",
                                     ciphertext=b"garbage", key_hint=row.key_hint)
        await uow.commit()
    assert (await w.outcome(await w.submit())).error.code == "stored_key_unreadable"


# --- blocked deletes ---


async def test_deletes_are_blocked_while_a_job_uses_the_data(tmp_path):
    w, gate, blocker = await queued_world(tmp_path)
    queued = await w.submit()
    with pytest.raises(HasQueuedJobsError) as info:
        await w.documents.delete(user_id=w.alice.id, document_id=w.doc.id)
    assert info.value.job_ids == (queued.job_id,)
    with pytest.raises(HasRunningJobError):  # the session has the running blocker too
        await w.sessions.delete(user_id=w.alice.id, session_id=w.session.id)
    with pytest.raises(ApiKeyInUseError):
        await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    await w.apikeys.set_key(user_id=w.alice.id, provider="gemini", api_key="sk-new-456")  # allowed
    gate.release()
    await w.runner.wait_idle()
    assert w.gem.calls[-1]["api_key"] == "sk-new-456"  # the queued job used the new key
    await w.documents.delete(user_id=w.alice.id, document_id=w.doc.id)
    await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    assert blocker


# --- retry ---


async def failed_row(w, response=BROKEN):
    w.gem.result = response
    row = await w.run()
    w.gem.result = _resp()
    return row


async def test_retry_overwrites_the_row_in_place(w):
    row = await failed_row(w)
    assert row.failure_kind == "invalid_json"
    job = await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)
    assert job.retry_of == row.analysis_id and job.input_ids == (w.doc.id,)
    done = await w.outcome(job)
    assert done.status == "finished" and done.result_id == row.analysis_id
    assert done.result_status == "ok"
    (stored,) = await w.stored()
    assert stored.analysis_id == row.analysis_id and stored.status == "ok"
    assert stored.failure_kind is None and stored.error is None and stored.payload is not None
    assert stored.created_at > row.created_at
    first, retry = w.gem.calls
    assert retry["system_prompt"].endswith(RETRY_SUFFIX)
    assert not first["system_prompt"].endswith(RETRY_SUFFIX)


async def test_a_failed_retry_overwrites_too_and_can_be_retried_again(w):
    row = await failed_row(w)
    w.gem.result = _resp(finish="length")
    done = await w.outcome(await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id))
    assert done.result_status == "failed"
    (stored,) = await w.stored()
    assert stored.analysis_id == row.analysis_id and stored.failure_kind == "length"
    w.gem.result = _resp()
    await w.outcome(await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id))
    (stored,) = await w.stored()
    assert stored.status == "ok"
    assert all(c["system_prompt"].count(RETRY_SUFFIX) <= 1 for c in w.gem.calls)


@pytest.mark.parametrize("response", [
    _resp(),                                                  # ok
    _resp({**GOOD, "keywords": ["a", "b"]}),                  # partial
    ProviderError("auth", "gemini", status_code=401),         # failed, other
    _resp(finish="content_filter"),                           # failed, other
])
async def test_only_broken_output_rows_are_retryable(w, response):
    row = await failed_row(w, response)
    with pytest.raises(NotRetryableError):
        await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)
    assert len(w.runner.store) == 0


async def test_retry_of_another_users_row_is_not_found(w):
    row = await failed_row(w)
    with pytest.raises(NotFoundError):
        await w.service.submit_retry(user_id=w.bob.id, analysis_id=row.analysis_id)


async def test_retry_of_a_row_made_with_an_inactive_builtin_model(tmp_path):
    w = await JobWorld(tmp_path, pinned={"ollama": "qwen3.5:4b"}).setup()
    row = build_analysis(w.doc, provider="ollama", model=INACTIVE_OLLAMA_MODEL, status="failed",
                         payload=None, token_usage=None, error="output was not valid JSON",
                         failure_kind="invalid_json")
    async with w.store.uow_factory() as uow:
        await uow.analyses.add(user_id=w.alice.id, result=row)
        await uow.commit()
    with pytest.raises(ModelNotActiveError):
        await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)


async def test_retry_needs_a_saved_key(w):
    row = await failed_row(w)
    await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    with pytest.raises(MissingApiKeyError):
        await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)


async def test_second_retry_of_a_waiting_row_is_a_duplicate_and_the_row_is_locked(tmp_path):
    w, gate, _ = await queued_world(tmp_path)
    gate.release()
    await w.runner.wait_idle()
    w.gem.result = BROKEN
    row = await w.run()
    w.gem.result = _resp()
    gate.event.clear()
    blocker = await w.submit()  # holds the gemini permit
    job = await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)
    with pytest.raises(DuplicateJobError):
        await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)
    with pytest.raises(HasQueuedJobsError):
        await w.service.delete(user_id=w.alice.id, analysis_id=row.analysis_id)
    gate.release()
    assert (await w.outcome(job)).result_id == row.analysis_id
    await w.service.delete(user_id=w.alice.id, analysis_id=row.analysis_id)
    assert blocker


async def test_row_deleted_before_the_retry_starts_is_result_gone(tmp_path):
    w, gate, _ = await queued_world(tmp_path)
    gate.release()
    await w.runner.wait_idle()
    row = await failed_row(w)
    gate.event.clear()
    await w.submit()  # holds the permit
    job = await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id)
    await w.uow_delete("analyses", analysis_id=row.analysis_id)
    gate.release()
    done = await w.outcome(job)
    assert done.status == "failed" and done.error.code == "result_gone"


async def test_retry_uses_the_key_saved_when_it_runs(w):
    row = await failed_row(w)
    await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    await w.apikeys.set_key(user_id=w.alice.id, provider="gemini", api_key="sk-later-789")
    await w.outcome(await w.service.submit_retry(user_id=w.alice.id, analysis_id=row.analysis_id))
    assert w.gem.calls[-1]["api_key"] == "sk-later-789"
