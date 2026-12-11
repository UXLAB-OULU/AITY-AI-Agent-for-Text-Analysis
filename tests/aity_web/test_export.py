"""Session export (docs/export.md): the zip, its CSV columns and escaping, every status,
running jobs left out, ownership and the format parameter.
"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, datetime

import pytest
import pytest_asyncio

from _api_fixtures import assert_error, register
from aity_web.services.export_service import (
    ANALYSIS_COLUMNS,
    COMPARISON_COLUMNS,
    DOCUMENT_COLUMNS,
    SYNTHESIS_COLUMNS,
    csv_bytes,
    escape_cell,
    export_filename,
)
from test_analysis_jobs import Gate
from test_analysis_service import _resp
from test_api_comparisons_syntheses import ResultsApp
from test_api_jobs import API, BUILTIN, no_ecologits  # noqa: F401 (autouse fixture)
from test_comparison_synthesis_services import SYN

FILES = {"session.txt", "documents.csv", "analyses.csv", "comparisons.csv", "syntheses.csv"}


# --- helpers without the app ---


@pytest.mark.parametrize("text, expected", [
    ("=SUM(A1)", "'=SUM(A1)"),
    ("+1", "'+1"),
    ("-2", "'-2"),
    ("@cmd", "'@cmd"),
    ("\tx", "'\tx"),
    ("plain", "plain"),
    ("a=b", "a=b"),
    ("", ""),
])
def test_escape_cell(text, expected):
    assert escape_cell(text) == expected


@pytest.mark.parametrize("name, expected", [
    ("Literature review – LLM hallucination", "aity-Literature-review-LLM-hallucination-2026-12-09.zip"),
    ("Kävijät / ÅÖ", "aity-Kavijat-AO-2026-12-09.zip"),
    ("???", "aity-session-2026-12-09.zip"),
    ("x" * 100, f"aity-{'x' * 60}-2026-12-09.zip"),
])
def test_export_filename(name, expected):
    assert export_filename(name, datetime(2026, 12, 9, 23, 0, tzinfo=UTC)) == expected


def test_csv_bytes_bom_quoting_and_empty_cells():
    data = csv_bytes(("a", "b", "c", "d"), [("x, y", None, True, 'say "hi"')])
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig") == 'a,b,c,d\r\n"x, y",,true,"say ""hi"""\r\n'


# --- over HTTP ---


@pytest_asyncio.fixture
async def app():
    a = await ResultsApp().start()
    yield a
    await a.close()


def _unzip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _rows(data: bytes) -> list[dict[str, str]]:
    assert data.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def _header(data: bytes) -> tuple[str, ...]:
    return tuple(next(csv.reader(io.StringIO(data.decode("utf-8-sig")))))


async def _export(app, **params):
    return await app.client.get(f"{API}/sessions/{app.sid}/export", params=params or None)


@pytest.mark.asyncio
async def test_export_zip_matches_the_api(app):
    comparison = (await app.finished(await app.compare()))["result_id"]
    app.gem.result = _resp(SYN)
    synthesis = (await app.finished(await app.synthesise()))["result_id"]

    r = await _export(app, format="csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith('attachment; filename="aity-SMS-pilot-')
    files = _unzip(r.content)
    assert set(files) == FILES

    assert files["session.txt"].decode("utf-8-sig").startswith("Session: SMS pilot\r\nDescription: \r\nCreated: ")
    assert _header(files["documents.csv"]) == DOCUMENT_COLUMNS
    assert _header(files["analyses.csv"]) == ANALYSIS_COLUMNS
    assert _header(files["comparisons.csv"]) == COMPARISON_COLUMNS
    assert _header(files["syntheses.csv"]) == SYNTHESIS_COLUMNS

    documents = (await app.client.get(f"{API}/sessions/{app.sid}/documents")).json()
    analyses = (await app.client.get(f"{API}/sessions/{app.sid}/analyses")).json()
    doc_rows = _rows(files["documents.csv"])
    assert [d["document_id"] for d in doc_rows] == [d["id"] for d in documents]
    assert doc_rows[0]["filename"] == "a.txt" and doc_rows[0]["source_type"] == "txt"

    analysis_rows = {row["analysis_id"]: row for row in _rows(files["analyses.csv"])}
    assert set(analysis_rows) == {a["analysis_id"] for a in analyses}
    ok = analysis_rows[app.a]
    api_ok = next(a for a in analyses if a["analysis_id"] == app.a)
    assert ok["status"] == "ok" and ok["document_name"] == "a.txt"
    assert ok["summary"] == api_ok["payload"]["summary"]
    assert ok["keywords"] == "; ".join(api_ok["payload"]["keywords"])
    first_topic = api_ok["payload"]["topics"][0]
    assert ok["topics"].startswith(f"{first_topic['label']}: {first_topic['description']}")
    assert ok["truncated"] == "false" and ok["created_at"].endswith("Z")

    failed = analysis_rows[app.failed]  # every status is exported
    assert failed["status"] == "failed" and failed["failure_kind"] == "invalid_json"
    assert failed["error"] and failed["summary"] == "" and failed["keywords"] == ""

    (cmp_row,) = _rows(files["comparisons.csv"])
    assert cmp_row["comparison_id"] == comparison
    assert (cmp_row["analysis_a_id"], cmp_row["analysis_b_id"]) == (app.a, app.b)
    assert (cmp_row["document_a"], cmp_row["document_b"]) == ("a.txt", "b.txt")
    assert cmp_row["same_document"] == "false" and cmp_row["status"] == "ok"
    assert cmp_row["shared_keywords"] == "qiskit; cirq"
    assert cmp_row["more_energy"] in {"A", "B", "equal"}

    (syn_row,) = _rows(files["syntheses.csv"])
    assert syn_row["synthesis_id"] == synthesis
    assert syn_row["input_analysis_ids"] == "; ".join([app.a, app.b, app.c])
    assert syn_row["document_names"] == "a.txt; b.txt; c.txt"
    assert syn_row["synthesis"] == SYN["synthesis"]


@pytest.mark.asyncio
async def test_untrusted_text_is_escaped(app):
    await app.upload("=HYPERLINK(evil).txt", b"Paper text.")
    files = _unzip((await _export(app)).content)
    names = [row["filename"] for row in _rows(files["documents.csv"])]
    assert "'=HYPERLINK(evil).txt" in names


@pytest.mark.asyncio
async def test_queued_and_running_jobs_are_left_out(app):
    before = len(_rows(_unzip((await _export(app)).content)["analyses.csv"]))
    gate = Gate(app.oll)
    app.oll.result = _resp()
    running = await app.submit(target=BUILTIN, doc=app.doc_a)
    queued = await app.submit(target=BUILTIN, doc=app.doc_b)
    assert running.status_code == queued.status_code == 202
    await gate.entered.wait()

    r = await _export(app)
    assert r.status_code == 200
    assert len(_rows(_unzip(r.content)["analyses.csv"])) == before
    gate.release()
    await app.runner.wait_idle()
    assert len(_rows(_unzip((await _export(app)).content)["analyses.csv"])) == before + 2


@pytest.mark.asyncio
async def test_only_csv_format(app):
    assert (await _export(app)).status_code == 200  # csv is the default
    assert_error(await _export(app, format="json"), 422, "validation_error")


@pytest.mark.asyncio
async def test_another_users_session_is_not_found(app):
    app.client.cookies.clear()
    assert_error(await _export(app), 401, "not_authenticated")
    await register(app.client, "bob")
    assert_error(await _export(app), 404, "not_found")
