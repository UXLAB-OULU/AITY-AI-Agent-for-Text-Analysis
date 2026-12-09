"""Truncation in the analysis path (ADR-007): analyze() fits the text, the row records it,
a retry repeats the cut, and documents from before W6 are counted at run time."""

from __future__ import annotations

import math
from uuid import uuid4

import pytest
import pytest_asyncio

import aity_web.services.analysis_service as svc
from _catalog_fixtures import catalog_with_inactive_builtin_model
from aity_web.llm.catalog import ModelCatalog
from aity_web.llm.registry import LLMProviderRegistry, ModelHandle
from aity_web.models import Document
from aity_web.models.analysis_payload import llm_analysis_payload_schema
from aity_web.models.llm_config import LLMConfig
from aity_web.services.analysis_service import analyze
from aity_web.services.cache_key import clean_text, count_words, text_sha256
from aity_web.services.truncation import (
    CHARS_PER_TOKEN,
    CHAT_TEMPLATE_TOKENS,
    prompt_overhead_chars,
    truncation_warning,
)
from aity_web.services.upload_storage import text_path_for
from test_analysis_jobs import BROKEN, JobWorld
from test_analysis_service import FakeGemini, FakeOllama, FakeShim, _resp

pytestmark = pytest.mark.asyncio

GEMINI = LLMConfig(provider="gemini", model="gemini-3.5-flash-lite")
BUILTIN = LLMConfig(provider="ollama", model="qwen3.5:4b")
PINNED = {"ollama": "qwen3.5:4b"}

#: 10 paragraphs of 22 words each (220 words).
PARAS = [f"Paragraph {i} " + " ".join(f"word{i}x{j}" for j in range(20)) + "." for i in range(10)]
LONG = "\n\n".join(PARAS)
WORD_CAP = 50  # inside paragraph 3; the cut falls after paragraph 2 (44 words)


@pytest.fixture(autouse=True)
def no_ecologits(monkeypatch):
    monkeypatch.setattr(svc, "init_ecologits", lambda: None)


def _window_for_chars(catalog: ModelCatalog, chars: int) -> int:
    """A gemini context window whose character budget is `chars` (or 1-2 more)."""
    spec = catalog.model("gemini", GEMINI.model)
    overhead = prompt_overhead_chars(
        ModelHandle("gemini", spec, FakeGemini(None)), "default_analysis",
        llm_analysis_payload_schema(),
    )
    return 8192 + CHAT_TEMPLATE_TOKENS + math.ceil((chars + overhead) / CHARS_PER_TOKEN)


def small_catalog(*, gemini_chars: int | None = None, builtin_words: int | None = None) -> ModelCatalog:
    """The test catalogue with a small gemini window and/or a small Built-in word cap."""
    base = catalog_with_inactive_builtin_model()
    data = base.model_dump(mode="json")
    if gemini_chars is not None:
        (gem,) = [m for m in data["providers"]["gemini"]["models"] if m["id"] == GEMINI.model]
        gem["context_window"] = _window_for_chars(base, gemini_chars)
    if builtin_words is not None:
        (qwen,) = [m for m in data["providers"]["ollama"]["models"] if m["id"] == BUILTIN.model]
        qwen["max_input_words"] = builtin_words
    return ModelCatalog.model_validate(data)


def registry_for(catalog: ModelCatalog, *, gemini=None, ollama=None):
    reg = LLMProviderRegistry(catalog, pinned=PINNED)
    gem, oll = FakeGemini(gemini or _resp()), FakeOllama(ollama or _resp())
    reg.register(FakeGemini, factory=lambda: gem)
    reg.register(FakeOllama, factory=lambda: oll)
    return reg, gem, oll


def sent_document(adapter) -> str:
    return adapter.calls[-1]["messages"][-1]["content"]


# --- analyze() ---


async def test_built_in_word_cap_cuts_at_the_paragraph_and_names_aity_built_in():
    reg, _, oll = registry_for(small_catalog(builtin_words=WORD_CAP))
    out = await analyze(LONG, BUILTIN, registry=reg, shim=FakeShim([]))
    assert out.status == "ok"
    assert (out.used_words, count_words(LONG)) == (44, 220)
    assert out.truncation_warning == truncation_warning(44, 220, "AITY Built-in")
    sent = sent_document(oll)
    assert PARAS[1] in sent and "Paragraph 2" not in sent


async def test_cloud_context_window_cuts_and_names_the_model():
    reg, gem, _ = registry_for(small_catalog(gemini_chars=len(PARAS[0]) + 10))
    out = await analyze(LONG, GEMINI, "k", registry=reg)
    assert out.used_words == 22
    assert out.truncation_warning.endswith("(input limit of Gemini 3.5 Flash-Lite).")
    assert PARAS[0] in sent_document(gem) and "Paragraph 1" not in sent_document(gem)


async def test_text_within_the_limits_is_sent_whole():
    reg, gem, _ = registry_for(catalog_with_inactive_builtin_model())
    out = await analyze(LONG, GEMINI, "k", registry=reg)
    assert out.used_words == 220 and out.truncation_warning is None
    assert LONG in sent_document(gem)


async def test_a_failed_call_still_records_the_cut():
    reg, *_ = registry_for(small_catalog(builtin_words=WORD_CAP), ollama=RuntimeError("down"))
    out = await analyze(LONG, BUILTIN, registry=reg, shim=FakeShim([]))
    assert out.status == "failed" and out.used_words == 44 and out.truncation_warning is not None


# --- stored rows ---


@pytest_asyncio.fixture
async def world(tmp_path):
    w = JobWorld(tmp_path, catalog=small_catalog(gemini_chars=len(PARAS[0]) + 10,
                                                  builtin_words=WORD_CAP), pinned=PINNED)
    await w.setup()
    w.long = await w.documents.upload(
        user_id=w.alice.id, session_id=w.session.id, filename="long.txt", data=LONG.encode()
    )
    yield w
    await w.runner.shutdown(wait_s=0)


async def test_truncated_row_is_flagged(world):
    assert world.long.word_count == 220
    row = await world.run("ollama", "qwen3.5:4b", doc=world.long)
    assert row.status == "ok" and row.truncated and row.used_words == 44
    assert row.truncation_warning == truncation_warning(44, 220, "AITY Built-in")
    (stored,) = [r for r in await world.stored() if r.analysis_id == row.analysis_id]
    assert stored == row


async def test_row_within_the_limits_records_its_words(world):
    row = await world.run(doc=world.doc)
    assert not row.truncated and row.truncation_warning is None
    assert row.used_words == world.doc.word_count


async def test_a_retry_repeats_the_same_cut(world):
    world.gem.result = BROKEN
    row = await world.run(doc=world.long)
    assert row.failure_kind == "invalid_json" and row.used_words == 22 and row.truncated
    world.gem.result = _resp()
    job = await world.service.submit_retry(user_id=world.alice.id, analysis_id=row.analysis_id)
    await world.outcome(job)
    first, retry = world.gem.calls
    assert first["messages"] == retry["messages"]
    (stored,) = [r for r in await world.stored() if r.analysis_id == row.analysis_id]
    assert stored.status == "ok"
    assert (stored.used_words, stored.truncation_warning) == (row.used_words, row.truncation_warning)


async def test_document_from_before_w6_is_counted_from_its_text(world):
    """word_count is None on old rows: the warning's total comes from the loaded text."""
    did = uuid4()
    path = text_path_for(user_id=world.alice.id, session_id=world.session.id,
                         document_id=did, uploaded_at=world.doc.uploaded_at)
    world.storage.write(path, LONG.encode())
    old = Document(**{**world.doc.model_dump(), "id": did, "text_path": path,
                      "text_sha256": text_sha256(clean_text(LONG)),
                      "char_count": len(LONG), "word_count": None})
    async with world.store.uow_factory() as uow:
        await uow.documents.add(user_id=world.alice.id, document=old)
        await uow.commit()
    row = await world.run("ollama", "qwen3.5:4b", doc=old)
    assert row.used_words == 44
    assert row.truncation_warning == truncation_warning(44, 220, "AITY Built-in")
