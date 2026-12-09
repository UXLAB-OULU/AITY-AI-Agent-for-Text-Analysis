"""Repository contract suite (ADR-004 §7.9).

Every test runs against each backend in BACKENDS, so the same tests prove the
in-memory fakes behave like the database:

* "memory"   - repositories/memory.py, always.
* "postgres" - repositories/sqlalchemy/ on a real PostgreSQL, opt-in:

      # bash (database from compose.dev.yml)
      AITY_DB_TESTS=1 python -m pytest tests/aity_web/test_repository_contract.py tests/db -v
      # PowerShell
      $env:AITY_DB_TESTS = "1"; python -m pytest tests/aity_web/test_repository_contract.py tests/db -v

  The database comes from AITY_TEST_DATABASE_URL (default: the compose.dev.yml
  test database). Its name must contain "test": every test empties the tables.
  The schema is brought to head with the Alembic migrations once per run.

A backend fixture provides a fresh, empty store, a UnitOfWork factory and
the controllable clock the repositories use for the timestamps they set.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
import pytest_asyncio

from aity_web.models import (
    AnalysisResult,
    ComparisonResult,
    Document,
    SustainabilityMetrics,
    SynthesisResult,
)
from aity_web.repositories import UNSET, ConflictError, NotFoundError, UnitOfWork
from aity_web.repositories.memory import InMemoryStore

pytestmark = pytest.mark.asyncio

T0 = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)


class FakeClock:
    """Each call returns a time one second later than the previous one."""

    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@dataclass
class Backend:
    name: str
    uow: Callable[[], UnitOfWork]
    clock: FakeClock


@asynccontextmanager
async def _memory_backend() -> AsyncIterator[Backend]:
    clock = FakeClock()
    yield Backend("memory", InMemoryStore(clock=clock).uow_factory, clock)


# --- PostgreSQL (opt-in) ------------------------------------------------------------

DB_TESTS = os.environ.get("AITY_DB_TESTS") == "1"
DEFAULT_TEST_DATABASE_URL = "postgresql://aity:aity-dev@127.0.0.1:5432/aity_test"
_TABLES = (
    "user_api_keys, synthesis_inputs, syntheses, comparisons, analysis_results, documents, "
    "sessions, users"
)


def postgres_test_url() -> str:
    from aity_web.db import database_url

    url = database_url(
        os.environ.get("AITY_TEST_DATABASE_URL") or DEFAULT_TEST_DATABASE_URL,
        env="AITY_TEST_DATABASE_URL",
    )
    from sqlalchemy.engine import make_url

    if "test" not in (make_url(url).database or ""):
        raise RuntimeError("AITY_TEST_DATABASE_URL must name a database containing 'test'")
    return url




@pytest.fixture(scope="session")
def migrated_database() -> str:
    """Bring the test database to head once per run (sync: Alembic runs its
    own event loop)."""
    from aity_web.db.migrate import upgrade

    url = postgres_test_url()
    upgrade(url)
    return url


@asynccontextmanager
async def _postgres_backend(url: str) -> AsyncIterator[Backend]:
    from sqlalchemy import pool, text

    from aity_web.db import make_engine, make_session_factory, make_uow_factory

    engine = make_engine(url, poolclass=pool.NullPool)  # one event loop per test
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"TRUNCATE {_TABLES} CASCADE"))
        clock = FakeClock()
        yield Backend("postgres", make_uow_factory(make_session_factory(engine), clock=clock), clock)
    finally:
        await engine.dispose()


BACKENDS = ["memory"] + (["postgres"] if DB_TESTS else [])


@pytest_asyncio.fixture(params=BACKENDS)
async def backend(request) -> AsyncIterator[Backend]:
    if request.param == "postgres":
        url = request.getfixturevalue("migrated_database")
        async with _postgres_backend(url) as be:
            yield be
    else:
        async with _memory_backend() as be:
            yield be


# --- builders --------------------------------------------------------------------


async def make_user(be: Backend, username: str = "mintu") -> UUID:
    async with be.uow() as uow:
        user = await uow.users.add(username=username, password_hash="$2b$12$hash")
        await uow.commit()
    return user.id


async def make_session(be: Backend, user_id: UUID, name: str = "SMS pilot") -> UUID:
    async with be.uow() as uow:
        s = await uow.sessions.add(user_id=user_id, name=name)
        await uow.commit()
    return s.id


def build_document(user_id: UUID, session_id: UUID, *, uploaded_at: datetime | None = None) -> Document:
    doc_id = uuid4()
    return Document(
        id=doc_id, session_id=session_id, user_id=user_id,
        original_filename="qsl-survey.pdf", source_type="pdf",
        text_path=f"{user_id}/{session_id}/{doc_id}_{user_id}_20261125T100000Z.txt",
        text_sha256="a" * 64, char_count=1234, uploaded_at=uploaded_at or T0,
    )


async def make_document(be: Backend, user_id: UUID, session_id: UUID, **kw) -> Document:
    doc = build_document(user_id, session_id, **kw)
    async with be.uow() as uow:
        await uow.documents.add(user_id=user_id, document=doc)
        await uow.commit()
    return doc


def build_analysis(doc: Document, *, created_at: datetime | None = None, **kw) -> AnalysisResult:
    created = created_at or T0
    data = dict(
        analysis_id=uuid4(), session_id=doc.session_id, document_id=doc.id, user_id=doc.user_id,
        provider="gemini", model="gemini-3.5-flash-lite", prompt_variant="default_analysis",
        payload={
            "summary": "A short summary.",
            "keywords": ["quantum software"],
            "topics": [{"label": "SE", "description": "Why."}],
        },
        token_usage={"prompt_tokens": 100, "output_tokens": 50},
        sustainability=SustainabilityMetrics.unavailable(latency_seconds=2.0),
        content_hash="b" * 64, cache_key_version=1, status="ok",
        created_at=created, finished_at=created + timedelta(seconds=2),
    )
    data.update(kw)
    return AnalysisResult(**data)


async def make_analysis(be: Backend, doc: Document, **kw) -> AnalysisResult:
    result = build_analysis(doc, **kw)
    async with be.uow() as uow:
        await uow.analyses.add(user_id=doc.user_id, result=result)
        await uow.commit()
    return result


@pytest_asyncio.fixture
async def world(backend):
    """Two users; Alice has one session with one document and one analysis."""
    alice = await make_user(backend, "alice")
    bob = await make_user(backend, "bob")
    sid = await make_session(backend, alice)
    doc = await make_document(backend, alice, sid)
    res = await make_analysis(backend, doc)
    return backend, alice, bob, sid, doc, res


# --- unit of work -------------------------------------------------------------------


async def test_uncommitted_writes_are_rolled_back_on_exit(backend):
    async with backend.uow() as uow:
        await uow.users.add(username="ghost", password_hash="h")
    async with backend.uow() as uow:
        assert await uow.users.get_by_username(username="ghost") is None


async def test_exception_rolls_back_and_propagates(backend):
    with pytest.raises(RuntimeError, match="boom"):
        async with backend.uow() as uow:
            await uow.users.add(username="ghost", password_hash="h")
            raise RuntimeError("boom")
    async with backend.uow() as uow:
        assert await uow.users.get_by_username(username="ghost") is None


async def test_commit_is_visible_to_a_new_unit_of_work(backend):
    uid = await make_user(backend, "mintu")
    async with backend.uow() as uow:
        assert (await uow.users.get(user_id=uid)).username == "mintu"


async def test_explicit_rollback_discards_since_last_commit(backend):
    async with backend.uow() as uow:
        await uow.users.add(username="kept", password_hash="h")
        await uow.commit()
        await uow.users.add(username="dropped", password_hash="h")
        await uow.rollback()
        assert await uow.users.get_by_username(username="dropped") is None
        assert await uow.users.get_by_username(username="kept") is not None


async def test_uncommitted_writes_invisible_to_another_unit_of_work(backend):
    async with backend.uow() as writer:
        await writer.users.add(username="pending", password_hash="h")
        async with backend.uow() as reader:
            assert await reader.users.get_by_username(username="pending") is None
        await writer.commit()


async def test_repositories_unusable_outside_the_block(backend):
    uow = backend.uow()
    with pytest.raises(RuntimeError):
        await uow.users.get_by_username(username="x")


# --- users ---------------------------------------------------------------------------


async def test_user_add_get_and_lookup(backend):
    uid = await make_user(backend, "Mintu42")
    async with backend.uow() as uow:
        u = await uow.users.get(user_id=uid)
        assert u.username == "Mintu42" and u.created_at.tzinfo is not None
        assert (await uow.users.get_by_username(username="Mintu42")).id == uid
        assert await uow.users.get_by_username(username="mintu42") is None  # case-sensitive


async def test_duplicate_username_conflicts_but_case_differs_ok(backend):
    await make_user(backend, "alice")
    async with backend.uow() as uow:
        with pytest.raises(ConflictError):
            await uow.users.add(username="alice", password_hash="h")
    await make_user(backend, "Alice")


async def test_missing_user_not_found(backend):
    async with backend.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.users.get(user_id=uuid4())


async def test_update_password_hash_replaces_only_the_hash(backend):
    uid = await make_user(backend, "mintu")
    other = await make_user(backend, "alice")
    async with backend.uow() as uow:
        before = await uow.users.get(user_id=uid)
        await uow.users.update_password_hash(user_id=uid, password_hash="$new$hash")
        await uow.commit()
    async with backend.uow() as uow:
        after = await uow.users.get(user_id=uid)
        assert after.password_hash == "$new$hash"
        assert after.model_dump(exclude={"password_hash"}) == before.model_dump(
            exclude={"password_hash"}
        )
        assert (await uow.users.get(user_id=other)).password_hash == "$2b$12$hash"


async def test_update_password_hash_unknown_user_or_empty_hash(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.users.update_password_hash(user_id=uuid4(), password_hash="$h")
        with pytest.raises(ValueError):
            await uow.users.update_password_hash(user_id=uid, password_hash="")
        assert (await uow.users.get(user_id=uid)).password_hash == "$2b$12$hash"


async def test_update_password_hash_dropped_without_commit(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        await uow.users.update_password_hash(user_id=uid, password_hash="$new$hash")
    async with backend.uow() as uow:
        assert (await uow.users.get(user_id=uid)).password_hash == "$2b$12$hash"


async def test_set_tokens_valid_after_replaces_only_that_field(backend):
    uid = await make_user(backend, "mintu")
    other = await make_user(backend, "alice")
    at = datetime(2026, 12, 3, 10, 0, 5, tzinfo=timezone.utc)
    async with backend.uow() as uow:
        before = await uow.users.get(user_id=uid)
        assert before.tokens_valid_after is None
        await uow.users.set_tokens_valid_after(user_id=uid, at=at)
        await uow.commit()
    async with backend.uow() as uow:
        after = await uow.users.get(user_id=uid)
        assert after.tokens_valid_after == at
        assert after.model_dump(exclude={"tokens_valid_after"}) == before.model_dump(
            exclude={"tokens_valid_after"}
        )
        assert (await uow.users.get(user_id=other)).tokens_valid_after is None


async def test_set_tokens_valid_after_can_move_forward_and_keeps_utc(backend):
    uid = await make_user(backend)
    helsinki = timezone(timedelta(hours=2))
    async with backend.uow() as uow:
        await uow.users.set_tokens_valid_after(
            user_id=uid, at=datetime(2026, 12, 3, 12, 0, tzinfo=helsinki)
        )
        await uow.users.set_tokens_valid_after(
            user_id=uid, at=datetime(2026, 12, 3, 13, 0, tzinfo=helsinki)
        )
        await uow.commit()
    async with backend.uow() as uow:
        got = (await uow.users.get(user_id=uid)).tokens_valid_after
    assert got == datetime(2026, 12, 3, 11, 0, tzinfo=timezone.utc)
    assert got.utcoffset() == timedelta(0)


async def test_set_tokens_valid_after_unknown_user_naive_time_or_no_commit(backend):
    uid = await make_user(backend)
    at = datetime(2026, 12, 3, tzinfo=timezone.utc)
    async with backend.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.users.set_tokens_valid_after(user_id=uuid4(), at=at)
        with pytest.raises(ValueError):
            await uow.users.set_tokens_valid_after(user_id=uid, at=datetime(2026, 12, 3))
        await uow.users.set_tokens_valid_after(user_id=uid, at=at)  # dropped: no commit
    async with backend.uow() as uow:
        assert (await uow.users.get(user_id=uid)).tokens_valid_after is None


# --- sessions ---------------------------------------------------------------------------


async def test_session_add_and_get(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        s = await uow.sessions.add(user_id=uid, name="  SMS pilot ", description="  ")
        await uow.commit()
    async with backend.uow() as uow:
        got = await uow.sessions.get(user_id=uid, session_id=s.id)
    assert got == s
    assert got.name == "SMS pilot" and got.description is None
    assert got.created_at == got.updated_at


async def test_session_add_for_unknown_user_not_found(backend):
    async with backend.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.sessions.add(user_id=uuid4(), name="x")


async def test_session_list_order_paging_and_isolation(backend):
    alice, bob = await make_user(backend, "alice"), await make_user(backend, "bob")
    first = await make_session(backend, alice, "first")
    second = await make_session(backend, alice, "second")
    await make_session(backend, bob, "bobs")
    async with backend.uow() as uow:
        assert [s.id for s in await uow.sessions.list(user_id=alice)] == [second, first]
        await uow.sessions.touch(user_id=alice, session_id=first)
        assert [s.id for s in await uow.sessions.list(user_id=alice)] == [first, second]
        assert [s.id for s in await uow.sessions.list(user_id=alice, limit=1, offset=1)] == [second]
        assert await uow.sessions.list(user_id=uuid4()) == []
        with pytest.raises(ValueError):
            await uow.sessions.list(user_id=alice, limit=0)
        with pytest.raises(ValueError):
            await uow.sessions.list(user_id=alice, offset=-1)


async def test_session_update_name_description_and_unset(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        s = await uow.sessions.add(user_id=uid, name="old", description="desc")
        renamed = await uow.sessions.update(user_id=uid, session_id=s.id, name="new")
        assert (renamed.name, renamed.description) == ("new", "desc")
        assert renamed.updated_at > s.updated_at and renamed.created_at == s.created_at
        cleared = await uow.sessions.update(user_id=uid, session_id=s.id, description=None)
        assert (cleared.name, cleared.description) == ("new", None)
        same = await uow.sessions.update(user_id=uid, session_id=s.id, name=UNSET, description=UNSET)
        assert (same.name, same.description) == ("new", None)
        with pytest.raises(ValueError):  # pydantic ValidationError is a ValueError
            await uow.sessions.update(user_id=uid, session_id=s.id, name="   ")
        await uow.commit()
    async with backend.uow() as uow:
        assert (await uow.sessions.get(user_id=uid, session_id=s.id)).name == "new"


async def test_session_touch_bumps_updated_at_only(backend):
    uid = await make_user(backend)
    sid = await make_session(backend, uid)
    async with backend.uow() as uow:
        before = await uow.sessions.get(user_id=uid, session_id=sid)
        after = await uow.sessions.touch(user_id=uid, session_id=sid)
    assert after.updated_at > before.updated_at
    assert (after.name, after.description, after.created_at) == (before.name, before.description, before.created_at)


async def test_session_delete_cascades_and_returns_text_paths(world):
    be, alice, _, sid, doc, res = world
    doc2 = await make_document(be, alice, sid, uploaded_at=T0 + timedelta(minutes=1))
    other_sid = await make_session(be, alice, "kept")
    kept_doc = await make_document(be, alice, other_sid)
    async with be.uow() as uow:
        paths = await uow.sessions.delete(user_id=alice, session_id=sid)
        await uow.commit()
    assert paths == [doc.text_path, doc2.text_path]
    async with be.uow() as uow:
        for call in (
            uow.sessions.get(user_id=alice, session_id=sid),
            uow.documents.get(user_id=alice, document_id=doc.id),
            uow.analyses.get(user_id=alice, analysis_id=res.analysis_id),
        ):
            with pytest.raises(NotFoundError):
                await call
        assert (await uow.documents.get(user_id=alice, document_id=kept_doc.id)) == kept_doc


async def test_session_empty_delete_returns_no_paths(backend):
    uid = await make_user(backend)
    sid = await make_session(backend, uid)
    async with backend.uow() as uow:
        assert await uow.sessions.delete(user_id=uid, session_id=sid) == []


# --- documents -----------------------------------------------------------------------------


async def test_document_add_get_list(world):
    be, alice, _, sid, doc, _ = world
    later = await make_document(be, alice, sid, uploaded_at=T0 + timedelta(minutes=5))
    async with be.uow() as uow:
        assert await uow.documents.get(user_id=alice, document_id=doc.id) == doc
        assert [d.id for d in await uow.documents.list_for_session(user_id=alice, session_id=sid)] == [doc.id, later.id]


async def test_document_word_count_round_trip(world):
    """word_count is stored as given; None (uploads before W6) stays None."""
    be, alice, _, sid, doc, _ = world
    counted = build_document(alice, sid).model_copy(update={"word_count": 4727})
    async with be.uow() as uow:
        await uow.documents.add(user_id=alice, document=counted)
        await uow.commit()
    async with be.uow() as uow:
        assert (await uow.documents.get(user_id=alice, document_id=counted.id)).word_count == 4727
        assert (await uow.documents.get(user_id=alice, document_id=doc.id)).word_count is None


async def test_document_count_by_session(world):
    be, alice, bob, sid, doc, _ = world
    await make_document(be, alice, sid, uploaded_at=T0 + timedelta(minutes=5))
    empty_sid = await make_session(be, alice, "empty")
    bobs_sid = await make_session(be, bob, "bob's")
    await make_document(be, bob, bobs_sid)
    async with be.uow() as uow:
        counts = await uow.documents.count_by_session(
            user_id=alice, session_ids=[sid, empty_sid, bobs_sid, uuid4()]
        )
        assert counts == {sid: 2}  # empty, other users' and missing sessions are left out
        assert await uow.documents.count_by_session(user_id=alice, session_ids=[]) == {}
        assert await uow.documents.count_by_session(user_id=bob, session_ids=[sid, bobs_sid]) == {bobs_sid: 1}


async def test_document_add_checks(world):
    be, alice, bob, sid, doc, _ = world
    async with be.uow() as uow:
        with pytest.raises(ValueError):  # user_id mismatch: programming error
            await uow.documents.add(user_id=bob, document=build_document(alice, sid))
        with pytest.raises(NotFoundError):  # bob's document in alice's session
            await uow.documents.add(user_id=bob, document=build_document(bob, sid))
        with pytest.raises(NotFoundError):  # session does not exist
            await uow.documents.add(user_id=alice, document=build_document(alice, uuid4()))
        with pytest.raises(ConflictError):  # id reused
            await uow.documents.add(user_id=alice, document=doc)


async def test_document_delete_cascades_analyses(world):
    be, alice, _, sid, doc, res = world
    async with be.uow() as uow:
        deleted = await uow.documents.delete(user_id=alice, document_id=doc.id)
        await uow.commit()
    assert deleted == doc
    async with be.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id)
        assert await uow.documents.list_for_session(user_id=alice, session_id=sid) == []
        await uow.sessions.get(user_id=alice, session_id=sid)  # session kept


# --- analyses -------------------------------------------------------------------------------


async def test_analysis_get_and_lists_newest_first(world):
    be, alice, _, sid, doc, res = world
    newer = await make_analysis(be, doc, created_at=T0 + timedelta(hours=1), status="partial",
                                error="11 keywords (max 10)")
    failed = await make_analysis(be, doc, created_at=T0 + timedelta(hours=2), status="failed",
                                 payload=None, token_usage=None, error="TimeoutError",
                                 failure_kind="other")
    async with be.uow() as uow:
        assert await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id) == res
        assert await uow.analyses.get(user_id=alice, analysis_id=failed.analysis_id) == failed
        expected = [failed.analysis_id, newer.analysis_id, res.analysis_id]
        assert [a.analysis_id for a in await uow.analyses.list_for_document(user_id=alice, document_id=doc.id)] == expected
        assert [a.analysis_id for a in await uow.analyses.list_for_session(user_id=alice, session_id=sid)] == expected


async def test_analysis_used_words_and_truncation_round_trip(world):
    """ADR-007: used_words and the truncation fields come back as stored; None (rows from
    before W6) stays None, and a retry's replace() writes them."""
    be, alice, _, _, doc, res = world
    warning = "Only the first 5,000 of 7,240 words were analysed; ..."
    cut = await make_analysis(be, doc, created_at=T0 + timedelta(hours=1), used_words=5000,
                              truncated=True, truncation_warning=warning)
    whole = await make_analysis(be, doc, created_at=T0 + timedelta(hours=2), used_words=12)
    async with be.uow() as uow:
        assert await uow.analyses.get(user_id=alice, analysis_id=cut.analysis_id) == cut
        assert await uow.analyses.get(user_id=alice, analysis_id=whole.analysis_id) == whole
        assert (await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id)).used_words is None
        new = res.model_copy(update={"used_words": 40, "truncated": True, "truncation_warning": "w"})
        await uow.analyses.replace(user_id=alice, result=new)
        await uow.commit()
    async with be.uow() as uow:
        assert await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id) == new


async def test_analysis_add_checks(world):
    be, alice, bob, sid, doc, res = world
    other_sid = await make_session(be, alice, "other")
    async with be.uow() as uow:
        with pytest.raises(ValueError):  # user_id mismatch
            await uow.analyses.add(user_id=bob, result=build_analysis(doc))
        with pytest.raises(ValueError):  # wrong session for the document
            await uow.analyses.add(user_id=alice, result=build_analysis(doc, session_id=other_sid))
        bobs_view = build_analysis(doc, user_id=bob)
        with pytest.raises(NotFoundError):  # bob cannot attach to alice's document
            await uow.analyses.add(user_id=bob, result=bobs_view)
        with pytest.raises(ConflictError):
            await uow.analyses.add(user_id=alice, result=res)


async def test_analysis_delete_keeps_the_documents_other_analyses(world):
    be, alice, _, sid, doc, res = world
    other = await make_analysis(be, doc, created_at=T0 + timedelta(minutes=1))
    async with be.uow() as uow:
        await uow.analyses.delete(user_id=alice, analysis_id=res.analysis_id)
        await uow.commit()
    async with be.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id)
        kept = await uow.analyses.get(user_id=alice, analysis_id=other.analysis_id)
    assert kept == other


# --- credentials -----------------------------------------------------------------------------


async def test_credential_upsert_get_list_delete(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        assert await uow.credentials.get(user_id=uid, provider="gemini") is None
        first = await uow.credentials.upsert(
            user_id=uid, provider="gemini", ciphertext=b"c1", key_hint="AIzaSyB1k9Qx"
        )
        second = await uow.credentials.upsert(
            user_id=uid, provider="gemini", ciphertext=b"c2", key_hint="9Qx2"
        )
        assert (second.ciphertext, second.key_hint) == (b"c2", "9Qx2")
        assert second.created_at == first.created_at and second.updated_at > first.updated_at
        await uow.credentials.upsert(user_id=uid, provider="openai", ciphertext=b"c4", key_hint="o")
        await uow.credentials.upsert(user_id=uid, provider="anthropic", ciphertext=b"c3", key_hint="a")
        await uow.commit()
    async with backend.uow() as uow:
        assert await uow.credentials.get(user_id=uid, provider="gemini") == second
        assert [k.provider for k in await uow.credentials.list(user_id=uid)] == [
            "anthropic", "gemini", "openai"
        ]
        await uow.credentials.delete(user_id=uid, provider="gemini")
        assert await uow.credentials.get(user_id=uid, provider="gemini") is None
        with pytest.raises(NotFoundError):
            await uow.credentials.delete(user_id=uid, provider="gemini")


async def test_credential_for_unknown_user_not_found(backend):
    async with backend.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.credentials.upsert(
                user_id=uuid4(), provider="openai", ciphertext=b"c", key_hint="h"
            )


async def test_credentials_are_per_user(backend):
    alice, bob = await make_user(backend, "alice"), await make_user(backend, "bob")
    async with backend.uow() as uow:
        await uow.credentials.upsert(user_id=alice, provider="openai", ciphertext=b"a", key_hint="h")
        assert await uow.credentials.get(user_id=bob, provider="openai") is None
        assert await uow.credentials.list(user_id=bob) == []
        with pytest.raises(NotFoundError):
            await uow.credentials.delete(user_id=bob, provider="openai")


async def test_credential_ciphertext_is_kept_byte_for_byte(backend):
    uid = await make_user(backend)
    blob = bytes(range(256))  # not text: BYTEA, not a string column
    async with backend.uow() as uow:
        await uow.credentials.upsert(user_id=uid, provider="openai", ciphertext=blob, key_hint="h")
        await uow.commit()
    async with backend.uow() as uow:
        assert (await uow.credentials.get(user_id=uid, provider="openai")).ciphertext == blob


@pytest.mark.parametrize(
    "kw",
    [{"provider": "ollama"}, {"ciphertext": b""}, {"key_hint": ""}, {"key_hint": "x" * 13}],
)
async def test_credential_upsert_rejects_invalid_values(backend, kw):
    uid = await make_user(backend)
    args = {"provider": "openai", "ciphertext": b"c", "key_hint": "h", **kw}
    async with backend.uow() as uow:
        with pytest.raises(ValueError):
            await uow.credentials.upsert(user_id=uid, **args)
        assert await uow.credentials.list(user_id=uid) == []


async def test_credential_upsert_is_not_visible_before_commit(backend):
    uid = await make_user(backend)
    async with backend.uow() as uow:
        await uow.credentials.upsert(user_id=uid, provider="openai", ciphertext=b"c", key_hint="h")
    async with backend.uow() as uow:
        assert await uow.credentials.get(user_id=uid, provider="openai") is None


# --- ownership: another user's ids behave exactly like missing ids ----------------------------

OWNERSHIP_CALLS = {
    "sessions.get": lambda u, uid, w: u.sessions.get(user_id=uid, session_id=w["sid"]),
    "sessions.update": lambda u, uid, w: u.sessions.update(user_id=uid, session_id=w["sid"], name="x"),
    "sessions.touch": lambda u, uid, w: u.sessions.touch(user_id=uid, session_id=w["sid"]),
    "sessions.delete": lambda u, uid, w: u.sessions.delete(user_id=uid, session_id=w["sid"]),
    "documents.get": lambda u, uid, w: u.documents.get(user_id=uid, document_id=w["did"]),
    "documents.list_for_session": lambda u, uid, w: u.documents.list_for_session(user_id=uid, session_id=w["sid"]),
    "documents.delete": lambda u, uid, w: u.documents.delete(user_id=uid, document_id=w["did"]),
    "analyses.get": lambda u, uid, w: u.analyses.get(user_id=uid, analysis_id=w["aid"]),
    "analyses.list_for_document": lambda u, uid, w: u.analyses.list_for_document(user_id=uid, document_id=w["did"]),
    "analyses.list_for_session": lambda u, uid, w: u.analyses.list_for_session(user_id=uid, session_id=w["sid"]),
    "analyses.delete": lambda u, uid, w: u.analyses.delete(user_id=uid, analysis_id=w["aid"]),
}


@pytest.mark.parametrize("call", sorted(OWNERSHIP_CALLS))
@pytest.mark.parametrize("who", ["other_user", "missing_ids"])
async def test_not_found_for_other_users_and_missing_rows(world, call, who):
    be, alice, bob, sid, doc, res = world
    if who == "other_user":
        uid, ids = bob, {"sid": sid, "did": doc.id, "aid": res.analysis_id}
    else:
        uid, ids = alice, {"sid": uuid4(), "did": uuid4(), "aid": uuid4()}
    async with be.uow() as uow:
        with pytest.raises(NotFoundError):
            await OWNERSHIP_CALLS[call](uow, uid, ids)
    # nothing of alice's was touched
    async with be.uow() as uow:
        assert await uow.sessions.get(user_id=alice, session_id=sid)
        assert await uow.documents.get(user_id=alice, document_id=doc.id) == doc
        assert await uow.analyses.get(user_id=alice, analysis_id=res.analysis_id) == res


# --- comparisons and syntheses (ADR-010) ---------------------------------------------------

COMPARISON_PAYLOAD = {
    "summary": "Both cover X.\n\nOnly A covers Y.", "shared_keywords": ["x"],
    "keywords_only_a": ["y"], "keywords_only_b": [], "shared_topics": ["Topic X"],
    "topics_only_a": [], "topics_only_b": [],
}
SYNTHESIS_PAYLOAD = {"synthesis": "Together they cover X.", "shared_keywords": ["x"],
                     "shared_topics": []}
FAILED = dict(status="failed", payload=None, token_usage=None,
              error="output was not valid JSON", failure_kind="invalid_json")


def build_comparison(a: AnalysisResult, b: AnalysisResult, *, created_at: datetime | None = None,
                     **kw) -> ComparisonResult:
    created = created_at or T0
    data = dict(
        comparison_id=uuid4(), session_id=a.session_id, user_id=a.user_id,
        analysis_a_id=a.analysis_id, analysis_b_id=b.analysis_id,
        provider="anthropic", model="claude-haiku-5-5", prompt_variant="default_comparison",
        payload=COMPARISON_PAYLOAD, token_usage={"prompt_tokens": 900, "output_tokens": 300},
        sustainability={"more_energy": "equal", "more_co2e": "equal",
                        "energy_difference_kwh": 0, "co2e_difference_kg": 0,
                        "no_estimate_inputs": ["A", "B"]},
        status="ok", created_at=created, finished_at=created + timedelta(seconds=3),
    )
    data.update(kw)
    return ComparisonResult(**data)


def build_synthesis(inputs: list[AnalysisResult], *, created_at: datetime | None = None,
                    **kw) -> SynthesisResult:
    created = created_at or T0
    data = dict(
        synthesis_id=uuid4(), session_id=inputs[0].session_id, user_id=inputs[0].user_id,
        analysis_ids=[a.analysis_id for a in inputs],
        provider="ollama", model="qwen3.5:4b", prompt_variant="default_synthesis",
        payload=SYNTHESIS_PAYLOAD, token_usage={"prompt_tokens": 1500, "output_tokens": 400},
        sustainability={"energy_kwh": 0, "co2e_kg": 0,
                        "no_estimate_inputs": [str(i + 1) for i in range(len(inputs))]},
        status="ok", created_at=created, finished_at=created + timedelta(seconds=40),
    )
    data.update(kw)
    return SynthesisResult(**data)


async def make_comparison(be: Backend, a: AnalysisResult, b: AnalysisResult, **kw) -> ComparisonResult:
    result = build_comparison(a, b, **kw)
    async with be.uow() as uow:
        await uow.comparisons.add(user_id=a.user_id, result=result)
        await uow.commit()
    return result


async def make_synthesis(be: Backend, inputs: list[AnalysisResult], **kw) -> SynthesisResult:
    result = build_synthesis(inputs, **kw)
    async with be.uow() as uow:
        await uow.syntheses.add(user_id=inputs[0].user_id, result=result)
        await uow.commit()
    return result


@dataclass
class Graph:
    """Alice's session with doc1 (analyses a1, a2) and doc2 (b1, b2); Bob's own session."""

    be: Backend
    alice: UUID
    bob: UUID
    sid: UUID
    doc1: Document
    doc2: Document
    a1: AnalysisResult
    a2: AnalysisResult
    b1: AnalysisResult
    b2: AnalysisResult
    bob_analysis: AnalysisResult


@pytest_asyncio.fixture
async def graph(backend) -> Graph:
    alice = await make_user(backend, "alice")
    bob = await make_user(backend, "bob")
    sid = await make_session(backend, alice)
    doc1 = await make_document(backend, alice, sid)
    doc2 = await make_document(backend, alice, sid)
    a1 = await make_analysis(backend, doc1)
    a2 = await make_analysis(backend, doc1, provider="ollama", model="qwen3.5:4b")
    b1 = await make_analysis(backend, doc2)
    b2 = await make_analysis(backend, doc2, provider="openai", model="gpt-5.4-mini-2026-03-17")
    bob_doc = await make_document(backend, bob, await make_session(backend, bob))
    bob_analysis = await make_analysis(backend, bob_doc)
    return Graph(backend, alice, bob, sid, doc1, doc2, a1, a2, b1, b2, bob_analysis)


async def _ids(g: Graph) -> tuple[set[UUID], set[UUID], set[UUID]]:
    """Alice's remaining analysis, comparison and synthesis ids."""
    async with g.be.uow() as uow:
        return (
            {a.analysis_id for a in await uow.analyses.list_for_session(user_id=g.alice, session_id=g.sid)},
            {c.comparison_id for c in await uow.comparisons.list_for_session(user_id=g.alice, session_id=g.sid)},
            {y.synthesis_id for y in await uow.syntheses.list_for_session(user_id=g.alice, session_id=g.sid)},
        )


async def test_comparison_add_get_and_list_newest_first(graph):
    g = graph
    same_doc = await make_comparison(g.be, g.a1, g.a2)  # two models' readings of one document
    failed = await make_comparison(g.be, g.b1, g.a1, created_at=T0 + timedelta(hours=1), **FAILED)
    async with g.be.uow() as uow:
        assert await uow.comparisons.get(user_id=g.alice, comparison_id=same_doc.comparison_id) == same_doc
        assert await uow.comparisons.get(user_id=g.alice, comparison_id=failed.comparison_id) == failed
        listed = await uow.comparisons.list_for_session(user_id=g.alice, session_id=g.sid)
    assert [c.comparison_id for c in listed] == [failed.comparison_id, same_doc.comparison_id]
    assert listed[0].analysis_a_id == g.b1.analysis_id  # label order kept


async def test_synthesis_add_get_and_list_keep_input_order(graph):
    g = graph
    first = await make_synthesis(g.be, [g.b1, g.a2])
    second = await make_synthesis(g.be, [g.a1, g.b2], created_at=T0 + timedelta(hours=1), **FAILED)
    async with g.be.uow() as uow:
        got = await uow.syntheses.get(user_id=g.alice, synthesis_id=first.synthesis_id)
        listed = await uow.syntheses.list_for_session(user_id=g.alice, session_id=g.sid)
    assert got == first and got.analysis_ids == (g.b1.analysis_id, g.a2.analysis_id)
    assert listed == [second, first]


async def test_lists_are_empty_for_a_new_session(graph):
    g = graph
    sid = await make_session(g.be, g.alice, "empty")
    async with g.be.uow() as uow:
        assert await uow.comparisons.list_for_session(user_id=g.alice, session_id=sid) == []
        assert await uow.syntheses.list_for_session(user_id=g.alice, session_id=sid) == []


@pytest.mark.parametrize("kind", ["comparisons", "syntheses"])
async def test_add_checks_the_inputs(graph, kind):
    g = graph
    build = (lambda a, b, **kw: build_comparison(a, b, **kw)) if kind == "comparisons" else (
        lambda a, b, **kw: build_synthesis([a, b], **kw))
    other_sid = await make_session(g.be, g.alice, "other")
    other = await make_analysis(g.be, await make_document(g.be, g.alice, other_sid))
    async with g.be.uow() as uow:
        repo = getattr(uow, kind)
        with pytest.raises(ValueError):  # user_id mismatch
            await repo.add(user_id=g.bob, result=build(g.a1, g.b1))
        with pytest.raises(NotFoundError):  # an input of another user
            await repo.add(user_id=g.alice, result=build(g.a1, g.bob_analysis, user_id=g.alice))
        missing = build_analysis(g.doc1)  # never stored
        with pytest.raises(NotFoundError):
            await repo.add(user_id=g.alice, result=build(g.a1, missing))
        with pytest.raises(ValueError):  # an input from another session
            await repo.add(user_id=g.alice, result=build(g.a1, other))
        ok = build(g.a1, g.b1)
        await repo.add(user_id=g.alice, result=ok)
        with pytest.raises(ConflictError):
            await repo.add(user_id=g.alice, result=ok)


# --- replace (user-triggered retry, ADR-006 §4.10) ---


async def _replace_case(g: Graph, kind: str):
    """Store a failed row of the kind; return it with the name of its id field."""
    if kind == "analyses":
        stored = await make_analysis(g.be, g.doc1, payload=None, token_usage=None,
                                     status="failed", error="cut off", failure_kind="length")
        return stored, "analysis_id"
    if kind == "comparisons":
        return await make_comparison(g.be, g.a1, g.b1, **FAILED), "comparison_id"
    return await make_synthesis(g.be, [g.a1, g.b1, g.b2], **FAILED), "synthesis_id"


def _ok_copy(stored, kind: str):
    """The same request answered: an ok row with new times, built from the stored one."""
    data = stored.model_dump()
    data.update(status="ok", error=None, failure_kind=None,
                token_usage={"prompt_tokens": 7, "output_tokens": 8},
                created_at=T0 + timedelta(days=1), finished_at=T0 + timedelta(days=1, seconds=5))
    if kind == "analyses":
        data["payload"] = {"summary": "Retried.", "keywords": ["k"],
                           "topics": [{"label": "L", "description": "D"}]}
    elif kind == "comparisons":
        data["payload"] = COMPARISON_PAYLOAD
    else:
        data["payload"] = SYNTHESIS_PAYLOAD
    return type(stored).model_validate(data)


@pytest.mark.parametrize("kind", ["analyses", "comparisons", "syntheses"])
async def test_replace_overwrites_in_place_and_keeps_the_id(graph, kind):
    g = graph
    stored, id_field = await _replace_case(g, kind)
    new = _ok_copy(stored, kind)
    async with g.be.uow() as uow:
        assert await getattr(uow, kind).replace(user_id=g.alice, result=new) == new
        await uow.commit()
    async with g.be.uow() as uow:
        got = await getattr(uow, kind).get(user_id=g.alice, **{id_field: getattr(stored, id_field)})
    assert got == new and got.status == "ok" and got.failure_kind is None
    assert got.created_at == T0 + timedelta(days=1)
    # a failed retry overwrites too
    again = type(stored).model_validate({**new.model_dump(), "status": "failed", "payload": None,
                                         "error": "output was not valid JSON",
                                         "failure_kind": "schema_mismatch"})
    async with g.be.uow() as uow:
        await getattr(uow, kind).replace(user_id=g.alice, result=again)
        assert await getattr(uow, kind).get(
            user_id=g.alice, **{id_field: getattr(stored, id_field)}) == again


@pytest.mark.parametrize("kind", ["analyses", "comparisons", "syntheses"])
async def test_replace_refuses_missing_foreign_and_changed_rows(graph, kind):
    g = graph
    stored, id_field = await _replace_case(g, kind)
    new = _ok_copy(stored, kind)
    changed = {
        "analyses": {"model": "gemini-3.6-flash"},
        "comparisons": {"analysis_b_id": g.a2.analysis_id},
        "syntheses": {"analysis_ids": [g.b1.analysis_id, g.a1.analysis_id, g.b2.analysis_id]},
    }[kind]
    async with g.be.uow() as uow:
        repo = getattr(uow, kind)
        with pytest.raises(NotFoundError):  # gone
            await repo.replace(user_id=g.alice, result=type(stored).model_validate(
                {**new.model_dump(), id_field: uuid4()}))
        with pytest.raises(NotFoundError):  # another user's
            await repo.replace(user_id=g.bob, result=type(stored).model_validate(
                {**new.model_dump(), "user_id": g.bob}))
        with pytest.raises(ValueError, match="may not change"):
            await repo.replace(user_id=g.alice, result=type(stored).model_validate(
                {**new.model_dump(), **changed}))
    async with g.be.uow() as uow:
        assert await getattr(uow, kind).get(
            user_id=g.alice, **{id_field: getattr(stored, id_field)}) == stored


# --- deletion: results go with their inputs (ADR-010 §4.8) ---


async def test_deleting_an_analysis_deletes_what_was_built_on_it(graph):
    g = graph
    c_a1 = await make_comparison(g.be, g.a1, g.b1)
    c_b_side = await make_comparison(g.be, g.b2, g.a1)
    c_kept = await make_comparison(g.be, g.a2, g.b2)
    y_a1 = await make_synthesis(g.be, [g.b2, g.a1])
    y_kept = await make_synthesis(g.be, [g.a2, g.b1])
    async with g.be.uow() as uow:
        await uow.analyses.delete(user_id=g.alice, analysis_id=g.a1.analysis_id)
        await uow.commit()
    analyses, comparisons, syntheses = await _ids(g)
    assert g.a1.analysis_id not in analyses and len(analyses) == 3
    assert comparisons == {c_kept.comparison_id}
    assert syntheses == {y_kept.synthesis_id} and y_a1.synthesis_id not in syntheses
    assert c_a1.comparison_id not in comparisons and c_b_side.comparison_id not in comparisons
    async with g.be.uow() as uow:  # the kept synthesis still has all its inputs
        got = await uow.syntheses.get(user_id=g.alice, synthesis_id=y_kept.synthesis_id)
    assert got.analysis_ids == (g.a2.analysis_id, g.b1.analysis_id)


async def test_deleting_a_document_deletes_what_was_built_on_its_analyses(graph):
    g = graph
    await make_comparison(g.be, g.a1, g.b1)
    await make_comparison(g.be, g.a1, g.a2)
    await make_synthesis(g.be, [g.a2, g.b1])
    other_sid = await make_session(g.be, g.alice, "other")
    other_doc = await make_document(g.be, g.alice, other_sid)
    o1, o2 = await make_analysis(g.be, other_doc), await make_analysis(g.be, other_doc)
    kept_c = await make_comparison(g.be, o1, o2)
    async with g.be.uow() as uow:
        await uow.documents.delete(user_id=g.alice, document_id=g.doc1.id)
        await uow.commit()
    analyses, comparisons, syntheses = await _ids(g)
    assert analyses == {g.b1.analysis_id, g.b2.analysis_id}
    assert comparisons == set() and syntheses == set()
    async with g.be.uow() as uow:
        assert await uow.comparisons.get(user_id=g.alice, comparison_id=kept_c.comparison_id) == kept_c


async def test_deleting_a_document_without_results_on_it_keeps_the_others(graph):
    g = graph
    c = await make_comparison(g.be, g.b1, g.b2)
    y = await make_synthesis(g.be, [g.b1, g.a1])
    lone = await make_document(g.be, g.alice, g.sid)
    async with g.be.uow() as uow:
        await uow.documents.delete(user_id=g.alice, document_id=lone.id)
        await uow.commit()
    _, comparisons, syntheses = await _ids(g)
    assert comparisons == {c.comparison_id} and syntheses == {y.synthesis_id}


async def test_deleting_a_session_deletes_its_comparisons_and_syntheses(graph):
    g = graph
    c = await make_comparison(g.be, g.a1, g.b1)
    y = await make_synthesis(g.be, [g.a1, g.b1])
    async with g.be.uow() as uow:
        await uow.sessions.delete(user_id=g.alice, session_id=g.sid)
        await uow.commit()
    async with g.be.uow() as uow:
        with pytest.raises(NotFoundError):
            await uow.comparisons.get(user_id=g.alice, comparison_id=c.comparison_id)
        with pytest.raises(NotFoundError):
            await uow.syntheses.get(user_id=g.alice, synthesis_id=y.synthesis_id)


async def test_deleting_a_comparison_or_synthesis_keeps_its_inputs(graph):
    g = graph
    c = await make_comparison(g.be, g.a1, g.b1)
    y = await make_synthesis(g.be, [g.a1, g.b1])
    y_other = await make_synthesis(g.be, [g.a2, g.b1])
    async with g.be.uow() as uow:
        await uow.comparisons.delete(user_id=g.alice, comparison_id=c.comparison_id)
        await uow.syntheses.delete(user_id=g.alice, synthesis_id=y.synthesis_id)
        await uow.commit()
    analyses, comparisons, syntheses = await _ids(g)
    assert len(analyses) == 4 and comparisons == set() and syntheses == {y_other.synthesis_id}


async def test_result_writes_roll_back_without_commit(graph):
    g = graph
    async with g.be.uow() as uow:
        await uow.comparisons.add(user_id=g.alice, result=build_comparison(g.a1, g.b1))
        await uow.syntheses.add(user_id=g.alice, result=build_synthesis([g.a1, g.b1]))
    _, comparisons, syntheses = await _ids(g)
    assert comparisons == set() and syntheses == set()


RESULT_OWNERSHIP_CALLS = {
    "comparisons.get": lambda u, uid, w: u.comparisons.get(user_id=uid, comparison_id=w["cid"]),
    "comparisons.list_for_session": lambda u, uid, w: u.comparisons.list_for_session(user_id=uid, session_id=w["sid"]),
    "comparisons.delete": lambda u, uid, w: u.comparisons.delete(user_id=uid, comparison_id=w["cid"]),
    "syntheses.get": lambda u, uid, w: u.syntheses.get(user_id=uid, synthesis_id=w["yid"]),
    "syntheses.list_for_session": lambda u, uid, w: u.syntheses.list_for_session(user_id=uid, session_id=w["sid"]),
    "syntheses.delete": lambda u, uid, w: u.syntheses.delete(user_id=uid, synthesis_id=w["yid"]),
}


@pytest.mark.parametrize("call", sorted(RESULT_OWNERSHIP_CALLS))
@pytest.mark.parametrize("who", ["other_user", "missing_ids"])
async def test_results_not_found_for_other_users_and_missing_rows(graph, call, who):
    g = graph
    c = await make_comparison(g.be, g.a1, g.b1)
    y = await make_synthesis(g.be, [g.a1, g.b1])
    if who == "other_user":
        uid, ids = g.bob, {"sid": g.sid, "cid": c.comparison_id, "yid": y.synthesis_id}
    else:
        uid, ids = g.alice, {"sid": uuid4(), "cid": uuid4(), "yid": uuid4()}
    async with g.be.uow() as uow:
        with pytest.raises(NotFoundError):
            await RESULT_OWNERSHIP_CALLS[call](uow, uid, ids)
    async with g.be.uow() as uow:
        assert await uow.comparisons.get(user_id=g.alice, comparison_id=c.comparison_id) == c
        assert await uow.syntheses.get(user_id=g.alice, synthesis_id=y.synthesis_id) == y
