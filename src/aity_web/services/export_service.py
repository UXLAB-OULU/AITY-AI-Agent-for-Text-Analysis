"""Session export: one zip with a session text file and four CSV files (docs/export.md)."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from aity_web.models import Document
from aity_web.models.analysis_result import AnalysisResult
from aity_web.models.comparison_result import ComparisonResult
from aity_web.models.synthesis_result import SynthesisResult
from aity_web.services._common import UowFactory

#: Cells starting with one of these are prefixed with ' so spreadsheets read them as text.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
LIST_SEPARATOR = "; "
TOPIC_SEPARATOR = " | "
FILENAME_NAME_MAX = 60

DOCUMENT_COLUMNS = (
    "document_id", "filename", "source_type", "word_count", "char_count", "uploaded_at",
)
ANALYSIS_COLUMNS = (
    "analysis_id", "document_id", "document_name", "provider", "model", "status",
    "failure_kind", "error", "summary", "keywords", "topics", "used_words", "truncated",
    "truncation_warning", "prompt_tokens", "output_tokens", "total_tokens", "energy_kwh",
    "co2e_kg", "estimation_source", "estimate_status", "latency_seconds", "created_at",
    "finished_at",
)
COMPARISON_COLUMNS = (
    "comparison_id", "analysis_a_id", "analysis_b_id", "document_a", "document_b",
    "same_document", "provider", "model", "status", "failure_kind", "error", "summary",
    "shared_keywords", "keywords_only_a", "keywords_only_b", "shared_topics", "topics_only_a",
    "topics_only_b", "more_energy", "more_co2e", "energy_difference_kwh", "co2e_difference_kg",
    "no_estimate_inputs", "created_at", "finished_at",
)
SYNTHESIS_COLUMNS = (
    "synthesis_id", "input_analysis_ids", "document_names", "provider", "model", "status",
    "failure_kind", "error", "synthesis", "shared_keywords", "shared_topics", "energy_kwh_sum",
    "co2e_kg_sum", "no_estimate_inputs", "created_at", "finished_at",
)

Cell = str | int | float | bool | UUID | datetime | None


@dataclass(frozen=True)
class ExportFile:
    """A finished export: the download name and the zip bytes."""

    filename: str
    content: bytes


def escape_cell(value: str) -> str:
    """Prefix text that a spreadsheet would run as a formula (CSV injection)."""
    return "'" + value if value.startswith(FORMULA_PREFIXES) else value


def iso_utc(value: datetime) -> str:
    """ISO 8601 in UTC with a Z suffix."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _cell(value: Cell) -> str:
    """One CSV cell as text: empty for None, true/false, ISO times, escaped strings."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, (int, float, UUID)):
        return str(value)
    return escape_cell(value)


def csv_bytes(columns: Sequence[str], rows: Iterable[Sequence[Cell]]) -> bytes:
    """UTF-8 with BOM (Excel shows ä/ö), comma-separated, RFC 4180 quoting and CRLF lines."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(columns)
    writer.writerows([_cell(v) for v in row] for row in rows)
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def export_filename(session_name: str, day: datetime) -> str:
    """`aity-<name>-<YYYY-MM-DD>.zip`, the name reduced to ASCII letters, digits and dashes."""
    ascii_name = unicodedata.normalize("NFKD", session_name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_name).strip("-")[:FILENAME_NAME_MAX].strip("-")
    return f"aity-{slug or 'session'}-{day.astimezone(UTC):%Y-%m-%d}.zip"


def _joined(items: Iterable[str]) -> str:
    """A list in one cell, items joined with '; '."""
    return LIST_SEPARATOR.join(items)


class ExportService:
    """Builds a session's export in memory from its stored rows (finished results only)."""

    def __init__(self, uow_factory: UowFactory) -> None:
        """Create the service on a unit-of-work factory."""
        self._uow_factory = uow_factory

    async def export_csv(
        self, *, user_id: UUID, session_id: UUID, now: datetime | None = None
    ) -> ExportFile:
        """The session as a zip of CSV files; another user's session raises NotFoundError."""
        async with self._uow_factory() as uow:
            session = await uow.sessions.get(user_id=user_id, session_id=session_id)
            documents = await uow.documents.list_for_session(user_id=user_id, session_id=session_id)
            analyses = await uow.analyses.list_for_session(user_id=user_id, session_id=session_id)
            comparisons = await uow.comparisons.list_for_session(
                user_id=user_id, session_id=session_id
            )
            syntheses = await uow.syntheses.list_for_session(user_id=user_id, session_id=session_id)

        names = {d.id: d.original_filename for d in documents}
        doc_of = {a.analysis_id: a.document_id for a in analyses}

        def doc_name(analysis_id: UUID) -> str:
            """File name of the document an analysis belongs to, empty if unknown."""
            document_id = doc_of.get(analysis_id)
            return names.get(document_id, "") if document_id else ""

        session_txt = (
            f"Session: {session.name}\r\n"
            f"Description: {session.description or ''}\r\n"
            f"Created: {iso_utc(session.created_at)}\r\n"
        )
        files = {
            "session.txt": ("﻿" + session_txt).encode("utf-8"),
            "documents.csv": csv_bytes(
                DOCUMENT_COLUMNS, map(_document_row, _oldest_first(documents))
            ),
            "analyses.csv": csv_bytes(
                ANALYSIS_COLUMNS, (_analysis_row(a, names) for a in _oldest_first(analyses))
            ),
            "comparisons.csv": csv_bytes(
                COMPARISON_COLUMNS,
                (_comparison_row(c, doc_name, doc_of) for c in _oldest_first(comparisons)),
            ),
            "syntheses.csv": csv_bytes(
                SYNTHESIS_COLUMNS, (_synthesis_row(s, doc_name) for s in _oldest_first(syntheses))
            ),
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return ExportFile(
            filename=export_filename(session.name, now or datetime.now(UTC)),
            content=buffer.getvalue(),
        )


def _oldest_first(rows: Sequence[Any]) -> list[Any]:
    """Rows in the order they were created (documents by upload time)."""
    return sorted(rows, key=lambda r: r.uploaded_at if isinstance(r, Document) else r.created_at)


def _document_row(d: Document) -> list[Cell]:
    """One documents.csv row."""
    return [d.id, d.original_filename, d.source_type, d.word_count, d.char_count, d.uploaded_at]


def _analysis_row(a: AnalysisResult, names: dict[UUID, str]) -> list[Cell]:
    """One analyses.csv row; payload and token columns stay empty for failed rows."""
    payload, usage, s = a.payload, a.token_usage, a.sustainability
    return [
        a.analysis_id, a.document_id, names.get(a.document_id, ""), a.provider, a.model,
        a.status, a.failure_kind, a.error,
        payload.summary if payload else None,
        _joined(payload.keywords) if payload else None,
        TOPIC_SEPARATOR.join(f"{t.label}: {t.description}" for t in payload.topics)
        if payload else None,
        a.used_words, a.truncated, a.truncation_warning,
        usage.prompt_tokens if usage else None,
        usage.output_tokens if usage else None,
        usage.total_tokens if usage else None,
        s.energy_kwh, s.co2e_kg, s.estimation_source, s.estimate_status, s.latency_seconds,
        a.created_at, a.finished_at,
    ]


def _comparison_row(
    c: ComparisonResult, doc_name: Callable[[UUID], str], doc_of: dict[UUID, UUID]
) -> list[Cell]:
    """One comparisons.csv row with the input documents' names."""
    p, s = c.payload, c.sustainability
    doc_a, doc_b = doc_of.get(c.analysis_a_id), doc_of.get(c.analysis_b_id)
    return [
        c.comparison_id, c.analysis_a_id, c.analysis_b_id,
        doc_name(c.analysis_a_id), doc_name(c.analysis_b_id),
        doc_a is not None and doc_a == doc_b,
        c.provider, c.model, c.status, c.failure_kind, c.error,
        p.summary if p else None,
        *([_joined(getattr(p, f)) for f in (
            "shared_keywords", "keywords_only_a", "keywords_only_b",
            "shared_topics", "topics_only_a", "topics_only_b",
        )] if p else [None] * 6),
        s.more_energy, s.more_co2e, s.energy_difference_kwh, s.co2e_difference_kg,
        _joined(s.no_estimate_inputs), c.created_at, c.finished_at,
    ]


def _synthesis_row(y: SynthesisResult, doc_name: Callable[[UUID], str]) -> list[Cell]:
    """One syntheses.csv row; input ids and document names in input order."""
    p, s = y.payload, y.sustainability
    return [
        y.synthesis_id, _joined(str(i) for i in y.analysis_ids),
        _joined(doc_name(i) for i in y.analysis_ids),
        y.provider, y.model, y.status, y.failure_kind, y.error,
        p.synthesis if p else None,
        _joined(p.shared_keywords) if p else None,
        _joined(p.shared_topics) if p else None,
        s.energy_kwh, s.co2e_kg, _joined(s.no_estimate_inputs), y.created_at, y.finished_at,
    ]


__all__ = ["ExportFile", "ExportService", "csv_bytes", "escape_cell", "export_filename"]
