"""Table definitions (SQLAlchemy Core); the source of truth for the database schema."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    SmallInteger,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from aity_web.llm.types import PROVIDER_NAMES
from aity_web.models._result_rules import FAILURE_KINDS
from aity_web.models.document import FILENAME_MAX
from aity_web.models.session import SESSION_DESCRIPTION_MAX, SESSION_NAME_MAX
from aity_web.models.synthesis_result import SYNTHESIS_INPUTS_MAX
from aity_web.models.user import USERNAME_MAX
from aity_web.models.user_api_key import CLOUD_PROVIDER_NAMES, KEY_HINT_MAX

NAME_MAX = 200  # models._types.Name: model ids, prompt variant names

metadata = MetaData()


def _tz() -> DateTime:
    """Return the timezone-aware timestamp column type."""
    return DateTime(timezone=True)


def _in(column: str, values: tuple[str, ...]) -> str:
    """Build a SQL 'column IN (...)' check expression."""
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _result_checks(table: str) -> list[CheckConstraint]:
    """CHECKs shared by analysis_results, comparisons and syntheses (the row rules of
    models/_result_rules.py): status, payload, token usage, failure kind and times.
    """
    return [
        CheckConstraint("schema_version >= 1", name=f"ck_{table}_schema_version"),
        CheckConstraint(_in("provider", PROVIDER_NAMES), name=f"ck_{table}_provider"),
        CheckConstraint(_in("status", ("ok", "partial", "failed")), name=f"ck_{table}_status"),
        CheckConstraint("(status = 'failed') = (payload IS NULL)", name=f"ck_{table}_payload"),
        CheckConstraint(
            "status = 'failed' OR token_usage IS NOT NULL", name=f"ck_{table}_token_usage"
        ),
        # failed rows always carry a kind, other rows never do (ADR-006 §4.10)
        CheckConstraint(
            "(status = 'failed') = (failure_kind IS NOT NULL)", name=f"ck_{table}_failure_kind"
        ),
        CheckConstraint(
            f"failure_kind IS NULL OR {_in('failure_kind', FAILURE_KINDS)}",
            name=f"ck_{table}_failure_kind_value",
        ),
        CheckConstraint("finished_at >= created_at", name=f"ck_{table}_times"),
    ]


users = Table(
    "users",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("username", String(USERNAME_MAX), nullable=False),
    Column("password_hash", Text, nullable=False),
    Column("created_at", _tz(), nullable=False),
    # logout (ADR-005): tokens issued before this are rejected; NULL = no logout yet
    Column("tokens_valid_after", _tz(), nullable=True),
    UniqueConstraint("username", name="uq_users_username"),  # case-sensitive
    CheckConstraint("username ~ '^[A-Za-z0-9]+$'", name="ck_users_username_chars"),
)

sessions = Table(
    "sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_sessions_user", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("name", String(SESSION_NAME_MAX), nullable=False),
    Column("description", String(SESSION_DESCRIPTION_MAX), nullable=True),
    Column("created_at", _tz(), nullable=False),
    Column("updated_at", _tz(), nullable=False),
    # target of the composite ownership keys below
    UniqueConstraint("id", "user_id", name="uq_sessions_id_user"),
    CheckConstraint("updated_at >= created_at", name="ck_sessions_times"),
)
Index("ix_sessions_user_updated", sessions.c.user_id, sessions.c.updated_at.desc())

documents = Table(
    "documents",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("session_id", Uuid, nullable=False),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_documents_user", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("original_filename", String(FILENAME_MAX), nullable=False),
    Column("source_type", String(8), nullable=False),
    Column("text_path", Text, nullable=False),
    Column("text_sha256", String(64), nullable=False),
    Column("char_count", Integer, nullable=False),
    Column("word_count", Integer, nullable=True),  # NULL for uploads before W6 (migration 0004)
    Column("uploaded_at", _tz(), nullable=False),
    ForeignKeyConstraint(
        ["session_id", "user_id"], ["sessions.id", "sessions.user_id"],
        name="fk_documents_session", ondelete="CASCADE",
    ),
    UniqueConstraint("text_path", name="uq_documents_text_path"),
    UniqueConstraint("id", "session_id", "user_id", name="uq_documents_id_session_user"),
    CheckConstraint(_in("source_type", ("pdf", "docx", "txt")), name="ck_documents_source_type"),
    CheckConstraint("text_sha256 ~ '^[0-9a-f]{64}$'", name="ck_documents_text_sha256"),
    CheckConstraint("char_count >= 1", name="ck_documents_char_count"),
    CheckConstraint("word_count >= 1", name="ck_documents_word_count"),
)
Index(
    "ix_documents_user_session_uploaded",
    documents.c.user_id, documents.c.session_id, documents.c.uploaded_at.desc(),
)

analysis_results = Table(
    "analysis_results",
    metadata,
    Column("analysis_id", Uuid, primary_key=True),
    Column("schema_version", SmallInteger, nullable=False),
    Column("session_id", Uuid, nullable=False),
    Column("document_id", Uuid, nullable=False),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_analysis_results_user", ondelete="CASCADE"),
        nullable=False,
    ),
    # provenance
    Column("provider", String(32), nullable=False),
    Column("model", String(NAME_MAX), nullable=False),
    Column("prompt_variant", String(NAME_MAX), nullable=False),
    # blobs (read whole, never queried in v1). none_as_null: Python None is
    # SQL NULL, not the JSON value null (the CHECKs below test IS NULL).
    Column("payload", JSONB(none_as_null=True), nullable=True),
    Column("token_usage", JSONB(none_as_null=True), nullable=True),
    Column("sustainability", JSONB(none_as_null=True), nullable=False),
    # cache key: stored, never looked up in v1 (no analysis cache)
    Column("content_hash", String(64), nullable=False),
    Column("cache_key_version", Integer, nullable=False),
    # input handling (ADR-007); used_words NULL on rows from before W6 (migration 0004)
    Column("used_words", Integer, nullable=True),
    Column("truncated", Boolean, nullable=False),
    Column("truncation_warning", Text, nullable=True),
    # audit
    Column("status", String(8), nullable=False),
    Column("error", Text, nullable=True),
    Column("failure_kind", String(16), nullable=True),  # failed rows only (ADR-006 §4.10)
    Column("created_at", _tz(), nullable=False),
    Column("finished_at", _tz(), nullable=False),
    ForeignKeyConstraint(
        ["document_id", "session_id", "user_id"],
        ["documents.id", "documents.session_id", "documents.user_id"],
        name="fk_analysis_results_document", ondelete="CASCADE",
    ),
    ForeignKeyConstraint(
        ["session_id", "user_id"], ["sessions.id", "sessions.user_id"],
        name="fk_analysis_results_session", ondelete="CASCADE",
    ),
    *_result_checks("analysis_results"),
    CheckConstraint("content_hash ~ '^[0-9a-f]{64}$'", name="ck_analysis_results_content_hash"),
    CheckConstraint("cache_key_version >= 1", name="ck_analysis_results_cache_key_version"),
    CheckConstraint(
        "truncated = (truncation_warning IS NOT NULL)", name="ck_analysis_results_truncation"
    ),
    CheckConstraint("used_words >= 1", name="ck_analysis_results_used_words"),
    CheckConstraint(
        "NOT truncated OR used_words IS NOT NULL", name="ck_analysis_results_truncated_used_words"
    ),
)
# session feed
Index(
    "ix_analysis_results_user_session_created",
    analysis_results.c.user_id, analysis_results.c.session_id, analysis_results.c.created_at.desc(),
)
# one document's analyses
Index(
    "ix_analysis_results_user_document_created",
    analysis_results.c.user_id, analysis_results.c.document_id, analysis_results.c.created_at.desc(),
)


def _result_columns() -> list[Column]:
    """Provenance, blob and audit columns shared by comparisons and syntheses."""
    return [
        Column("provider", String(32), nullable=False),
        Column("model", String(NAME_MAX), nullable=False),
        Column("prompt_variant", String(NAME_MAX), nullable=False),
        Column("payload", JSONB(none_as_null=True), nullable=True),
        Column("token_usage", JSONB(none_as_null=True), nullable=True),
        # computed from the input analyses (ADR-010 §4.6)
        Column("sustainability", JSONB(none_as_null=True), nullable=False),
        Column("status", String(8), nullable=False),
        Column("error", Text, nullable=True),
        Column("failure_kind", String(16), nullable=True),
        Column("created_at", _tz(), nullable=False),
        Column("finished_at", _tz(), nullable=False),
    ]


def _analysis_fk(column: str, table: str) -> ForeignKey:
    """An input link to an analysis: the dependent row goes with the analysis (ADR-010 §4.8)."""
    return ForeignKey(
        "analysis_results.analysis_id", name=f"fk_{table}_{column}", ondelete="CASCADE"
    )


# Comparisons (ADR-010): two input analyses on the row; deleting either input deletes
# the comparison (database cascade). Inputs from the same session are checked by the
# service, not by a foreign key (§4.8).
comparisons = Table(
    "comparisons",
    metadata,
    Column("comparison_id", Uuid, primary_key=True),
    Column("schema_version", SmallInteger, nullable=False),
    Column("session_id", Uuid, nullable=False),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_comparisons_user", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("analysis_a_id", Uuid, _analysis_fk("analysis_a_id", "comparisons"), nullable=False),
    Column("analysis_b_id", Uuid, _analysis_fk("analysis_b_id", "comparisons"), nullable=False),
    *_result_columns(),
    ForeignKeyConstraint(
        ["session_id", "user_id"], ["sessions.id", "sessions.user_id"],
        name="fk_comparisons_session", ondelete="CASCADE",
    ),
    *_result_checks("comparisons"),
    CheckConstraint("analysis_a_id <> analysis_b_id", name="ck_comparisons_distinct_inputs"),
)
Index(
    "ix_comparisons_user_session_created",
    comparisons.c.user_id, comparisons.c.session_id, comparisons.c.created_at.desc(),
)
# deleting an analysis finds its comparisons without a table scan
Index("ix_comparisons_analysis_a", comparisons.c.analysis_a_id)
Index("ix_comparisons_analysis_b", comparisons.c.analysis_b_id)

# Syntheses (ADR-010): 2-5 inputs in synthesis_inputs. The link CASCADE alone would
# leave a synthesis with fewer inputs, so the analyses and documents repositories
# delete the dependent syntheses first (§4.8).
syntheses = Table(
    "syntheses",
    metadata,
    Column("synthesis_id", Uuid, primary_key=True),
    Column("schema_version", SmallInteger, nullable=False),
    Column("session_id", Uuid, nullable=False),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_syntheses_user", ondelete="CASCADE"),
        nullable=False,
    ),
    *_result_columns(),
    ForeignKeyConstraint(
        ["session_id", "user_id"], ["sessions.id", "sessions.user_id"],
        name="fk_syntheses_session", ondelete="CASCADE",
    ),
    *_result_checks("syntheses"),
)
Index(
    "ix_syntheses_user_session_created",
    syntheses.c.user_id, syntheses.c.session_id, syntheses.c.created_at.desc(),
)

synthesis_inputs = Table(
    "synthesis_inputs",
    metadata,
    Column(
        "synthesis_id", Uuid,
        ForeignKey("syntheses.synthesis_id", name="fk_synthesis_inputs_synthesis", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("position", SmallInteger, primary_key=True),  # 0-based label order
    Column(
        "analysis_id", Uuid, _analysis_fk("analysis_id", "synthesis_inputs"), nullable=False
    ),
    UniqueConstraint("synthesis_id", "analysis_id", name="uq_synthesis_inputs_synthesis_analysis"),
    CheckConstraint(
        f"position BETWEEN 0 AND {SYNTHESIS_INPUTS_MAX - 1}", name="ck_synthesis_inputs_position"
    ),
)
Index("ix_synthesis_inputs_analysis", synthesis_inputs.c.analysis_id)

# BYOK keys (ADR-005): one Fernet token per user and cloud provider
user_api_keys = Table(
    "user_api_keys",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column(
        "user_id", Uuid,
        ForeignKey("users.id", name="fk_user_api_keys_user", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("provider", String(16), nullable=False),
    Column("ciphertext", LargeBinary, nullable=False),
    # plaintext: lets the list endpoint show a mask without decrypting
    Column("key_hint", Text, nullable=False),
    Column("created_at", _tz(), nullable=False),
    Column("updated_at", _tz(), nullable=False),
    UniqueConstraint("user_id", "provider", name="uq_user_api_keys_user_provider"),
    CheckConstraint(_in("provider", CLOUD_PROVIDER_NAMES), name="ck_user_api_keys_provider"),
    CheckConstraint("octet_length(ciphertext) >= 1", name="ck_user_api_keys_ciphertext"),
    CheckConstraint(
        f"char_length(key_hint) BETWEEN 1 AND {KEY_HINT_MAX}", name="ck_user_api_keys_key_hint"
    ),
    CheckConstraint("updated_at >= created_at", name="ck_user_api_keys_times"),
)
