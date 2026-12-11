"""aity_web.db without a database: URL handling, table layout, the unit of
work's guards and the AnalysisResult <-> row mapping. The behaviour on a real
PostgreSQL is covered by the contract suite and tests/db (AITY_DB_TESTS=1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from aity_web.db import (
    DatabaseConfigError,
    SqlAlchemyUnitOfWork,
    database_url,
    make_engine,
    make_session_factory,
    make_uow_factory,
    metadata,
)
from aity_web.db.tables import analysis_results
from aity_web.models import (
    AnalysisResult,
    ComparisonResult,
    SustainabilityMetrics,
    SynthesisResult,
)
from aity_web.repositories.sqlalchemy.analyses import from_row, to_row

T0 = datetime(2026, 11, 25, 10, 0, tzinfo=timezone.utc)


# --- database_url -------------------------------------------------------------------


@pytest.mark.parametrize("raw", [
    "postgresql://aity:pw@localhost:5432/aity",
    "postgres://aity:pw@localhost:5432/aity",
    "postgresql+asyncpg://aity:pw@localhost:5432/aity",
    "  postgresql://aity:pw@localhost:5432/aity\n",
])
def test_database_url_switches_to_asyncpg(raw):
    assert database_url(raw) == "postgresql+asyncpg://aity:pw@localhost:5432/aity"


def test_database_url_from_environment(monkeypatch):
    monkeypatch.setenv("AITY_DATABASE_URL", "postgresql://u@db/aity")
    assert database_url() == "postgresql+asyncpg://u@db/aity"
    assert database_url("postgresql://u@other/x") == "postgresql+asyncpg://u@other/x"  # argument wins


@pytest.mark.parametrize("raw", [
    "", "   ", "sqlite+aiosqlite:///x.db", "postgresql+psycopg2://u@h/db",
    "mysql://u@h/db", "postgresql://u@h", "not a url",
])
def test_database_url_refuses(raw, monkeypatch):
    monkeypatch.delenv("AITY_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseConfigError):
        database_url(raw)


def test_database_url_missing_names_the_variable(monkeypatch):
    monkeypatch.delenv("AITY_DATABASE_URL", raising=False)
    with pytest.raises(DatabaseConfigError, match="AITY_DATABASE_URL"):
        database_url()


def test_error_message_never_contains_the_password():
    with pytest.raises(DatabaseConfigError) as info:
        database_url("mysql://u:secret-pw@h/db")
    assert "secret-pw" not in str(info.value)


def test_make_engine_does_not_connect():
    engine = make_engine("postgresql://u:pw@nowhere.invalid/aity")
    assert engine.url.drivername == "postgresql+asyncpg"
    assert make_session_factory(engine).kw["expire_on_commit"] is False


# --- tables ---------------------------------------------------------------------


def test_tables():
    assert set(metadata.tables) == {
        "users", "sessions", "documents", "analysis_results", "user_api_keys",
        "comparisons", "syntheses", "synthesis_inputs",
    }


def test_user_api_keys_layout():
    t = metadata.tables["user_api_keys"]
    assert [c.name for c in t.primary_key] == ["id"]
    uniques = {c.name: [col.name for col in c.columns] for c in t.constraints
               if type(c).__name__ == "UniqueConstraint"}
    assert uniques == {"uq_user_api_keys_user_provider": ["user_id", "provider"]}
    assert type(t.c.ciphertext.type).__name__ == "LargeBinary"
    assert not t.c.key_hint.nullable
    assert metadata.tables["users"].c.tokens_valid_after.nullable


def test_planned_indexes():
    indexes = {i.name for t in metadata.tables.values() for i in t.indexes}
    assert indexes == {
        "ix_sessions_user_updated",
        "ix_documents_user_session_uploaded",
        "ix_analysis_results_user_session_created",
        "ix_analysis_results_user_document_created",
        "ix_comparisons_user_session_created",
        "ix_comparisons_analysis_a",
        "ix_comparisons_analysis_b",
        "ix_syntheses_user_session_created",
        "ix_synthesis_inputs_analysis",
    }  # no cache-lookup index: no analysis cache in v1


def _fk_targets(table) -> dict[str, tuple[str, str]]:
    """Map each foreign key name to (referenced columns, ondelete)."""
    return {
        fk.name: (",".join(e.target_fullname for e in fk.elements), fk.ondelete)
        for fk in table.foreign_key_constraints
    }


def test_comparison_and_synthesis_inputs_cascade_with_their_analyses():
    comparisons, inputs = metadata.tables["comparisons"], metadata.tables["synthesis_inputs"]
    assert _fk_targets(comparisons)["fk_comparisons_analysis_a_id"] == (
        "analysis_results.analysis_id", "CASCADE")
    assert _fk_targets(comparisons)["fk_comparisons_analysis_b_id"] == (
        "analysis_results.analysis_id", "CASCADE")
    assert _fk_targets(inputs) == {
        "fk_synthesis_inputs_synthesis": ("syntheses.synthesis_id", "CASCADE"),
        "fk_synthesis_inputs_analysis_id": ("analysis_results.analysis_id", "CASCADE"),
    }
    assert [c.name for c in inputs.primary_key] == ["synthesis_id", "position"]


@pytest.mark.parametrize("table", ["analysis_results", "comparisons", "syntheses"])
def test_result_tables_check_failure_kind(table):
    checks = {c.name: str(c.sqltext) for c in metadata.tables[table].constraints
              if type(c).__name__ == "CheckConstraint"}
    assert checks[f"ck_{table}_failure_kind"] == "(status = 'failed') = (failure_kind IS NOT NULL)"
    assert "'other'" in checks[f"ck_{table}_failure_kind_value"]


def test_analysis_columns_match_the_domain_model():
    assert set(analysis_results.c.keys()) == set(AnalysisResult.model_fields)


def test_comparison_and_synthesis_columns_match_the_domain_models():
    assert set(metadata.tables["comparisons"].c.keys()) == set(ComparisonResult.model_fields)
    # the inputs live in synthesis_inputs
    assert set(metadata.tables["syntheses"].c.keys()) == set(SynthesisResult.model_fields) - {
        "analysis_ids"}


# --- unit of work guards ------------------------------------------------------------


def _uow() -> SqlAlchemyUnitOfWork:
    engine = make_engine("postgresql://u@nowhere.invalid/aity")
    return make_uow_factory(make_session_factory(engine))()


@pytest.mark.asyncio
async def test_repositories_unusable_outside_the_block():
    with pytest.raises(RuntimeError):
        await _uow().users.get_by_username(username="x")


@pytest.mark.asyncio
async def test_unit_of_work_cannot_be_entered_twice():
    uow = _uow()
    async with uow:
        with pytest.raises(RuntimeError):
            async with uow:
                pass


def test_uow_has_the_sql_credential_repository():
    from aity_web.repositories.sqlalchemy import SqlAlchemyCredentialRepository

    assert isinstance(_uow().credentials, SqlAlchemyCredentialRepository)


# --- AnalysisResult <-> row ------------------------------------------------------------


class _Row:
    def __init__(self, mapping):
        self._mapping = mapping


def _result(**kw) -> AnalysisResult:
    data = dict(
        analysis_id=uuid4(), session_id=uuid4(), document_id=uuid4(), user_id=uuid4(),
        provider="ollama", model="qwen3.5:4b", prompt_variant="default_analysis",
        payload={"summary": "S.", "keywords": ["k"], "topics": [{"label": "L", "description": "D"}]},
        token_usage={"prompt_tokens": 10, "output_tokens": 5},
        sustainability=SustainabilityMetrics.unavailable(latency_seconds=1.5),
        content_hash="c" * 64, cache_key_version=1, status="ok",
        created_at=T0, finished_at=T0 + timedelta(seconds=2),
    )
    data.update(kw)
    return AnalysisResult(**data)


@pytest.mark.parametrize("kw", [
    {},
    {"status": "failed", "payload": None, "token_usage": None, "error": "TimeoutError",
     "failure_kind": "other"},
    {"truncated": True, "truncation_warning": "cut at 16k tokens", "used_words": 5000},
    {"used_words": 42},
])
def test_analysis_row_round_trip(kw):
    result = _result(**kw)
    row = to_row(result)
    assert set(row) == set(analysis_results.c.keys())
    for name in ("payload", "token_usage", "sustainability"):
        assert row[name] is None or isinstance(row[name], dict)  # JSON-ready
    assert from_row(_Row(row)) == result


def test_row_with_unknown_schema_version_is_refused():
    row = to_row(_result())
    row["schema_version"] = 2
    with pytest.raises(ValueError):
        from_row(_Row(row))
