"""Comparison and synthesis services (ADR-010 §4.1-§4.9, ADR-006 §4.10): submit checks, the
job's run, computed figures, failure kinds, retry, start-of-job guards, blocked and cascading
deletes, display.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
import pytest_asyncio

from _catalog_fixtures import INACTIVE_OLLAMA_MODEL
from aity_web.llm.catalog import ModelNotActiveError, UnknownModelError
from aity_web.llm.errors import ProviderError
from aity_web.llm.prompts import RETRY_SUFFIX
from aity_web.models import SustainabilityMetrics, llm_comparison_payload_schema
from aity_web.repositories import NotFoundError
from aity_web.services._inputs import (
    DuplicateDocumentInputError,
    Input,
    InputNotOkError,
    comparison_block,
    comparison_figures,
    synthesis_block,
    synthesis_figures,
)
from aity_web.services.analysis_service import MissingApiKeyError
from aity_web.services.comparison_service import ComparisonService
from aity_web.services.jobs import (
    DuplicateJobError,
    HasQueuedJobsError,
    NotRetryableError,
    TooManyJobsError,
)
from aity_web.services.synthesis_service import SynthesisService
from test_analysis_jobs import BUILTIN, GEMINI, Gate, JobWorld
from test_analysis_service import _resp
from test_repository_contract import build_analysis

pytestmark = pytest.mark.asyncio

CMP = {
    "summary": "Both cover quantum tools.\n\nA adds testing.",
    "shared_keywords": ["Qiskit", "cirq"], "keywords_only_a": ["testing"],
    "keywords_only_b": ["pennylane"], "shared_topics": ["Quantum Libraries"],
    "topics_only_a": [], "topics_only_b": ["Developer Experience"],
}
SYN = {"synthesis": "One combined text.", "shared_keywords": ["qiskit"], "shared_topics": []}
BROKEN = _resp(None, text="not json")


def metrics(energy=None, co2e=None, source="ecologits", status="ok"):
    if energy is None:
        return SustainabilityMetrics.unavailable(latency_seconds=1.0)
    return SustainabilityMetrics(energy_kwh=energy, co2e_kg=co2e if co2e is not None else energy / 2,
                                 estimate_status=status, estimation_source=source,
                                 latency_seconds=1.0)


class World(JobWorld):
    """Alice's session with three documents and an ok analysis of each (a1, a2, a3)."""

    def __init__(self, tmp_path, **kw):
        super().__init__(tmp_path, **kw)
        args = (self.store.uow_factory, self.apikeys)
        opts = dict(registry=self.registry, runner=self.runner, clock=self.clock)
        self.cmp = ComparisonService(*args, **opts)
        self.syn = SynthesisService(*args, **opts)

    async def setup(self, **kw):
        await super().setup(**kw)
        self.doc2 = await self.upload("second.txt", b"Second text.")
        self.doc3 = await self.upload("third.txt", b"Third text.")
        self.a1 = await self.add(self.doc, sustainability=metrics(0.002, 0.001))
        self.a2 = await self.add(self.doc2, sustainability=metrics(0.001, 0.003, "aity_cpu_model"))
        self.a3 = await self.add(self.doc3, sustainability=metrics())
        self.gem.result = _resp(CMP)
        return self

    async def upload(self, name, data, session=None):
        return await self.documents.upload(user_id=self.alice.id, session_id=(session or self.session).id,
                                           filename=name, data=data)

    async def add(self, doc, **kw):
        row = build_analysis(doc, **kw)
        async with self.store.uow_factory() as uow:
            await uow.analyses.add(user_id=doc.user_id, result=row)
            await uow.commit()
        return row

    async def compare(self, ids=None, target=GEMINI, *, user=None, session=None):
        return await self.cmp.submit_comparison(
            user_id=(user or self.alice).id, session_id=(session or self.session).id,
            analysis_ids=ids or (self.a1.analysis_id, self.a2.analysis_id),
            provider=target[0], model=target[1])

    async def synthesise(self, ids=None, target=GEMINI, *, user=None):
        return await self.syn.submit_synthesis(
            user_id=(user or self.alice).id, session_id=self.session.id,
            analysis_ids=ids or (self.a1.analysis_id, self.a2.analysis_id, self.a3.analysis_id),
            provider=target[0], model=target[1])

    async def comparisons(self):
        return await self.cmp.list_for_session(user_id=self.alice.id, session_id=self.session.id)

    async def syntheses(self):
        return await self.syn.list_for_session(user_id=self.alice.id, session_id=self.session.id)


@pytest_asyncio.fixture
async def w(tmp_path):
    world = await World(tmp_path).setup()
    yield world
    await world.runner.shutdown(wait_s=0)


async def held_world(tmp_path):
    """Gemini limited to one at a time; a gated first comparison holds the permit."""
    world = await World(tmp_path, limits={"ollama": 1, "gemini": 1}).setup()
    gate = Gate(world.gem)
    blocker = await world.compare((world.a2.analysis_id, world.a3.analysis_id))
    await gate.entered.wait()
    return world, gate, blocker


def ids(*rows):
    return tuple(r.analysis_id for r in rows)


# --- end to end ---


async def test_comparison_runs_and_stores_the_row(w):
    job = await w.compare()
    assert job.kind == "comparison" and job.input_ids == ids(w.a1, w.a2)
    assert set(job.document_ids) == {w.doc.id, w.doc2.id}
    done = await w.outcome(job)
    assert done.status == "finished" and done.result_status == "ok"
    (row,) = await w.comparisons()
    assert row.comparison_id == done.result_id
    assert (row.analysis_a_id, row.analysis_b_id) == ids(w.a1, w.a2)
    assert (row.provider, row.model, row.prompt_variant) == ("gemini", GEMINI[1], "default_comparison")
    assert row.payload.shared_keywords == ["qiskit", "cirq"]  # normalised
    assert row.error is None and row.failure_kind is None and row.token_usage is not None
    s = row.sustainability
    assert (s.more_energy, s.more_co2e, s.no_estimate_inputs) == ("A", "B", [])
    assert s.energy_difference_kwh == pytest.approx(0.001)

    (call,) = w.gem.calls
    assert call["api_key"] == "sk-test-123"
    assert call["response_schema"] == llm_comparison_payload_schema()
    assert "You compare two analysis results" in call["system_prompt"]
    block = json.loads(call["messages"][0]["content"].split("<inputs>\n")[1].split("\n</inputs>")[0])
    assert block["same_document"] is False
    assert [r["label"] for r in block["results"]] == ["A", "B"]
    assert set(block["results"][0]) == {"label", "provider", "model", "summary", "keywords", "topics"}
    assert w.events == []  # the call is not measured: no shim


async def test_synthesis_runs_and_stores_the_row(w):
    w.gem.result = _resp(SYN)
    done = await w.outcome(await w.synthesise())
    assert done.result_status == "ok"
    (row,) = await w.syntheses()
    assert row.analysis_ids == ids(w.a1, w.a2, w.a3) and row.prompt_variant == "default_synthesis"
    assert row.payload.shared_topics == []  # inputs may share nothing
    s = row.sustainability
    assert s.energy_kwh == pytest.approx(0.003) and s.co2e_kg == pytest.approx(0.004)
    assert s.no_estimate_inputs == ["3"] and s.sources == ["aity_cpu_model", "ecologits"]
    assert "You combine 2 to 5 analysis results" in w.gem.calls[0]["system_prompt"]


async def test_two_analyses_of_one_document_can_be_compared(w):
    again = await w.add(w.doc, provider="ollama", model=BUILTIN[1])
    done = await w.outcome(await w.compare(ids(w.a1, again)))
    assert done.result_status == "ok"
    assert '"same_document": true' in w.gem.calls[0]["messages"][0]["content"]


async def test_builtin_comparison_has_no_key_and_no_shim(w):
    w.oll.result = _resp(CMP)
    done = await w.outcome(await w.compare(target=BUILTIN))
    assert done.result_status == "ok"
    assert w.oll.calls[0]["api_key"] is None and w.events == []


async def test_partial_comparison_lists_its_issues(w):
    w.gem.result = _resp({**CMP, "keywords_only_a": ["cirq"]})
    await w.outcome(await w.compare())
    (row,) = await w.comparisons()
    assert row.status == "partial" and "keyword 'cirq' is in more than one" in row.error


@pytest.mark.parametrize("response, kind, usage", [
    (BROKEN, "invalid_json", True),
    (_resp({"summary": "s"}), "schema_mismatch", True),
    (_resp(CMP, finish="length"), "length", True),
    (_resp(CMP, finish="content_filter"), "other", True),
    (ProviderError("rate_limit", "gemini", status_code=429), "other", False),
])
async def test_failed_rows_keep_their_failure_kind_and_figures(w, response, kind, usage):
    w.gem.result = response
    done = await w.outcome(await w.compare())
    assert done.status == "finished" and done.result_status == "failed"
    (row,) = await w.comparisons()
    assert row.failure_kind == kind and row.payload is None and row.error
    assert (row.token_usage is not None) is usage
    assert row.sustainability.more_energy == "A"  # figures stored on failed rows too


# --- submit checks (ADR-010 §4.1) ---


async def test_submit_refuses_before_anything_is_queued(w):
    other_session = await w.sessions.create(user_id=w.alice.id, name="Other")
    elsewhere = await w.add(await w.upload("x.txt", b"Elsewhere.", other_session))
    with pytest.raises(NotFoundError):
        await w.compare(user=w.bob)                                   # another user's session
    with pytest.raises(NotFoundError):
        await w.compare(ids(w.a1, elsewhere))                         # input of another session
    with pytest.raises(NotFoundError):
        await w.compare((w.a1.analysis_id, uuid4()))
    with pytest.raises(UnknownModelError):
        await w.compare(target=("gemini", "no-such-model"))
    await w.apikeys.delete_key(user_id=w.alice.id, provider="gemini")
    with pytest.raises(MissingApiKeyError):
        await w.compare()
    assert len(w.runner.store) == 0 and w.gem.calls == []


async def test_inputs_must_be_ok(w):
    partial = await w.add(w.doc, status="partial", error="keywords: 2")
    failed = await w.add(w.doc2, status="failed", payload=None, token_usage=None,
                         error="output was not valid JSON", failure_kind="invalid_json")
    with pytest.raises(InputNotOkError) as info:
        await w.compare(ids(partial, w.a2))
    assert info.value.labels == ("A",) and "input A is not ok" in str(info.value)
    with pytest.raises(InputNotOkError) as info:
        await w.synthesise(ids(w.a3, partial, failed))
    assert info.value.labels == ("2", "3") and "inputs 2 and 3 are not ok" in str(info.value)


async def test_synthesis_takes_one_input_per_document(w):
    again = await w.add(w.doc)
    with pytest.raises(DuplicateDocumentInputError) as info:
        await w.synthesise(ids(w.a2, w.a1, again))
    assert info.value.labels == ("2", "3")


async def test_input_ok_check_comes_before_the_model_check(w):
    partial = await w.add(w.doc, status="partial", error="keywords: 2")
    with pytest.raises(InputNotOkError):
        await w.compare(ids(partial, w.a2), target=("gemini", "no-such-model"))


async def test_inactive_builtin_model_is_refused_but_inputs_from_it_are_fine(tmp_path):
    w = await World(tmp_path, pinned={"ollama": "qwen3.5:4b"}).setup()
    old = await w.add(w.doc3, provider="ollama", model=INACTIVE_OLLAMA_MODEL)
    with pytest.raises(ModelNotActiveError):
        await w.compare(target=("ollama", INACTIVE_OLLAMA_MODEL))
    done = await w.outcome(await w.compare(ids(w.a1, old)))
    assert done.result_status == "ok"
    await w.runner.shutdown(wait_s=0)


async def test_duplicates_compare_inputs_as_a_set_and_the_builtin_cap_applies(w):
    gate = Gate(w.oll)
    await w.compare(target=BUILTIN)
    with pytest.raises(DuplicateJobError):
        await w.compare(ids(w.a2, w.a1), target=BUILTIN)
    await w.synthesise(ids(w.a2, w.a1), target=BUILTIN)  # another kind is not a duplicate
    with pytest.raises(TooManyJobsError):
        await w.compare(ids(w.a1, w.a3), target=BUILTIN)
    gate.release()
    await w.runner.wait_idle()


async def test_wrong_input_counts_are_programming_errors(w):
    with pytest.raises(ValueError):
        await w.compare(ids(w.a1, w.a2, w.a3))
    with pytest.raises(ValueError):
        await w.synthesise(ids(w.a1))
    with pytest.raises(ValueError):
        await w.compare(ids(w.a1, w.a1))


# --- start-of-job guards ---


async def test_input_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await held_world(tmp_path)
    job = await w.compare()
    await w.uow_delete("analyses", analysis_id=w.a1.analysis_id)  # behind the blocked delete
    gate.release()
    done = await w.outcome(job)
    assert done.status == "failed" and done.error.code == "input_gone" and done.result_id is None


async def test_session_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await held_world(tmp_path)
    w.gem.result = _resp(SYN)
    job = await w.synthesise()
    await w.uow_delete("sessions", session_id=w.session.id)
    gate.release()
    assert (await w.outcome(job)).error.code == "session_gone"


async def test_key_deleted_before_the_job_starts(tmp_path):
    w, gate, _ = await held_world(tmp_path)
    job = await w.compare()
    async with w.store.uow_factory() as uow:
        await uow.credentials.delete(user_id=w.alice.id, provider="gemini")
        await uow.commit()
    gate.release()
    assert (await w.outcome(job)).error.code == "missing_api_key"


# --- blocked and cascading deletes ---


async def test_deletes_are_blocked_while_a_job_uses_the_inputs(tmp_path):
    w, gate, _ = await held_world(tmp_path)
    queued = await w.compare()
    with pytest.raises(HasQueuedJobsError) as info:
        await w.service.delete(user_id=w.alice.id, analysis_id=w.a1.analysis_id)
    assert info.value.job_ids == (queued.job_id,)
    with pytest.raises(HasQueuedJobsError):
        await w.documents.delete(user_id=w.alice.id, document_id=w.doc.id)
    gate.release()
    await w.runner.wait_idle()
    await w.documents.delete(user_id=w.alice.id, document_id=w.doc.id)


async def test_deleting_an_input_deletes_what_was_built_on_it(w):
    await w.outcome(await w.compare())
    w.gem.result = _resp(SYN)
    await w.outcome(await w.synthesise(ids(w.a2, w.a3)))
    await w.outcome(await w.synthesise(ids(w.a1, w.a3)))
    await w.service.delete(user_id=w.alice.id, analysis_id=w.a1.analysis_id)
    assert await w.comparisons() == []
    (kept,) = await w.syntheses()
    assert kept.analysis_ids == ids(w.a2, w.a3)
    await w.documents.delete(user_id=w.alice.id, document_id=w.doc3.id)
    assert await w.syntheses() == []


async def test_delete_and_get(w):
    await w.outcome(await w.compare())
    (row,) = await w.comparisons()
    assert await w.cmp.get(user_id=w.alice.id, comparison_id=row.comparison_id) == row
    with pytest.raises(NotFoundError):
        await w.cmp.get(user_id=w.bob.id, comparison_id=row.comparison_id)
    with pytest.raises(NotFoundError):
        await w.cmp.delete(user_id=w.bob.id, comparison_id=row.comparison_id)
    await w.cmp.delete(user_id=w.alice.id, comparison_id=row.comparison_id)
    assert await w.comparisons() == []


# --- retry (ADR-006 §4.10) ---


async def failed_comparison(w, response=BROKEN):
    w.gem.result = response
    done = await w.outcome(await w.compare())
    w.gem.result = _resp(CMP)
    return await w.cmp.get(user_id=w.alice.id, comparison_id=done.result_id)


async def test_retry_overwrites_the_comparison_in_place(w):
    row = await failed_comparison(w)
    job = await w.cmp.submit_retry(user_id=w.alice.id, comparison_id=row.comparison_id)
    assert job.retry_of == row.comparison_id and job.input_ids == ids(w.a1, w.a2)
    done = await w.outcome(job)
    assert done.result_id == row.comparison_id and done.result_status == "ok"
    (stored,) = await w.comparisons()
    assert stored.comparison_id == row.comparison_id and stored.status == "ok"
    assert stored.failure_kind is None and stored.created_at > row.created_at
    first, retry = w.gem.calls
    assert retry["system_prompt"] == first["system_prompt"] + "\n\n" + RETRY_SUFFIX
    assert retry["messages"] == first["messages"]  # the broken output is not sent back


async def test_a_failed_synthesis_retry_overwrites_too(w):
    w.gem.result = _resp(SYN, finish="length")
    await w.outcome(await w.synthesise())
    (row,) = await w.syntheses()
    w.gem.result = BROKEN
    done = await w.outcome(await w.syn.submit_retry(user_id=w.alice.id, synthesis_id=row.synthesis_id))
    assert done.result_status == "failed"
    (stored,) = await w.syntheses()
    assert stored.synthesis_id == row.synthesis_id and stored.failure_kind == "invalid_json"
    assert stored.analysis_ids == row.analysis_ids


@pytest.mark.parametrize("response", [
    _resp(CMP),                                               # ok
    _resp({**CMP, "keywords_only_a": ["cirq"]}),              # partial
    ProviderError("auth", "gemini", status_code=401),         # failed, other
])
async def test_only_broken_output_rows_are_retryable(w, response):
    row = await failed_comparison(w, response)
    with pytest.raises(NotRetryableError):
        await w.cmp.submit_retry(user_id=w.alice.id, comparison_id=row.comparison_id)


async def test_retry_of_another_users_row_and_a_second_retry(tmp_path):
    w, gate, _ = await held_world(tmp_path)
    gate.release()
    await w.runner.wait_idle()
    row = await failed_comparison(w)
    with pytest.raises(NotFoundError):
        await w.cmp.submit_retry(user_id=w.bob.id, comparison_id=row.comparison_id)
    gate.event.clear()
    await w.compare(ids(w.a1, w.a3))  # holds the gemini permit again
    job = await w.cmp.submit_retry(user_id=w.alice.id, comparison_id=row.comparison_id)
    with pytest.raises(DuplicateJobError):
        await w.cmp.submit_retry(user_id=w.alice.id, comparison_id=row.comparison_id)
    with pytest.raises(HasQueuedJobsError):  # the row cannot go while its retry waits
        await w.cmp.delete(user_id=w.alice.id, comparison_id=row.comparison_id)
    await w.uow_delete("comparisons", comparison_id=row.comparison_id)  # behind the guard
    gate.release()
    assert (await w.outcome(job)).error.code == "result_gone"


# --- display ---


async def test_show_reads_the_inputs_live(w):
    await w.outcome(await w.compare())
    w.gem.result = _resp(SYN)
    await w.outcome(await w.synthesise())
    (shown,) = await w.cmp.show_for_session(user_id=w.alice.id, session_id=w.session.id)
    assert [(s.label, s.analysis_id) for s in shown.inputs] == [("A", w.a1.analysis_id), ("B", w.a2.analysis_id)]
    assert shown.inputs[0].input.document.original_filename == "paper.txt"
    (row,) = await w.syntheses()
    one = await w.syn.show(user_id=w.alice.id, synthesis_id=row.synthesis_id)
    assert [s.label for s in one.inputs] == ["1", "2", "3"] and one.inputs[2].input.no_estimate


# --- computed figures and the prompt block ---


class _Doc:
    """Just enough of a Document for build_analysis and Input."""

    def __init__(self, doc_id=None):
        self.id, self.session_id, self.user_id = doc_id or uuid4(), uuid4(), uuid4()


def _input(label, energy, co2e, source="ecologits", doc=None):
    doc = doc or _Doc()
    analysis = build_analysis(doc, sustainability=metrics(energy, co2e, source))  # type: ignore[arg-type]
    return Input(label, analysis, doc)  # type: ignore[arg-type]


@pytest.mark.parametrize("a, b, energy, co2e", [
    ((0.2, 0.1), (0.1, 0.3), "A", "B"),
    ((0.1, 0.1), (0.1, 0.1), "equal", "equal"),
    ((None, None), (0.1, 0.0), "B", "equal"),
])
async def test_comparison_figures(a, b, energy, co2e):
    s = comparison_figures([_input("A", *a), _input("B", *b)])
    assert (s.more_energy, s.more_co2e) == (energy, co2e)
    assert s.no_estimate_inputs == (["A"] if a[0] is None else [])


async def test_synthesis_figures_with_no_estimates():
    s = synthesis_figures([_input("1", None, None), _input("2", 0.5, 0.25, "aity_cpu_model")])
    assert (s.energy_kwh, s.co2e_kg, s.no_estimate_inputs, s.sources) == (0.5, 0.25, ["1"], ["aity_cpu_model"])


async def test_blocks_carry_no_names_ids_or_figures():
    doc = _Doc()
    inputs = [_input("A", 0.2, 0.1, doc=doc), _input("B", 0.1, 0.1, doc=doc)]
    assert json.loads(comparison_block(inputs))["same_document"] is True
    assert "same_document" not in synthesis_block(inputs)
    text = comparison_block(inputs) + synthesis_block(inputs)
    for leaked in ("energy", "co2e", "_id", str(doc.id), "created_at", "filename"):
        assert leaked not in text
