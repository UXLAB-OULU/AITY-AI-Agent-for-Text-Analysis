"""Logging: key=value lines, request IDs (middleware) and job IDs (job runner)."""

from __future__ import annotations

import io
import logging
from uuid import uuid4

import pytest
from starlette.datastructures import Headers

from aity_web.api import create_app
from aity_web.api.middleware import REQUEST_ID_HEADER, incoming_request_id
from aity_web.log_context import (
    ContextFilter,
    KeyValueFormatter,
    configure_logging,
    job_id_var,
    parse_log_level,
    quote,
    request_id_var,
)
from aity_web.services.jobs import JobRunner

from _api_fixtures import PASSWORD, client_for, make_runtime


@pytest.fixture
def restore_logging():
    """Undo configure_logging(): root handlers and level, uvicorn and httpx loggers."""
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    names = ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore")
    others = {n: (list(logging.getLogger(n).handlers), logging.getLogger(n).propagate,
                  logging.getLogger(n).disabled, logging.getLogger(n).level) for n in names}
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    for n, (handlers, propagate, disabled, level) in others.items():
        logger = logging.getLogger(n)
        logger.handlers[:] = handlers
        logger.propagate, logger.disabled = propagate, disabled
        logger.setLevel(level)


def _record(msg="hello", *args, name="aity_web.test", level=logging.INFO, exc_info=None):
    record = logging.LogRecord(name, level, __file__, 1, msg, args, exc_info)
    ContextFilter().filter(record)
    return record


# --- format ---


def test_line_has_ts_level_logger_and_quoted_msg():
    line = KeyValueFormatter().format(_record("job %s queued", "abc"))
    assert line.startswith("ts=") and "Z level=INFO logger=aity_web.test " in line
    assert line.endswith('msg="job abc queued"')
    assert "request_id=" not in line and "job_id=" not in line


def test_ids_appear_only_when_set():
    req, job = request_id_var.set("r-1"), job_id_var.set("j-2")
    try:
        line = KeyValueFormatter().format(_record())
    finally:
        request_id_var.reset(req)
        job_id_var.reset(job)
    assert "request_id=r-1 job_id=j-2 msg=" in line


def test_quote_escapes_quotes_backslashes_and_line_breaks():
    assert quote('a "b" \\ c\nd\re') == '"a \\"b\\" \\\\ c\\nd\\re"'


def test_message_with_line_break_stays_on_one_line():
    line = KeyValueFormatter().format(_record("first\nsecond"))
    assert "\n" not in line


def test_exception_traceback_follows_the_line():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        record = _record("failed", exc_info=sys.exc_info())
    text = KeyValueFormatter().format(record)
    first, rest = text.split("\n", 1)
    assert first.endswith('msg="failed"')
    assert "ValueError: boom" in rest


@pytest.mark.parametrize("value, expected", [("", "INFO"), (None, "INFO"), ("debug", "DEBUG"),
                                             (" Warning ", "WARNING")])
def test_parse_log_level(value, expected):
    assert parse_log_level(value) == expected


def test_parse_log_level_rejects_unknown():
    with pytest.raises(ValueError, match="AITY_LOG_LEVEL"):
        parse_log_level("verbose")


def test_configure_logging_once_replaces_its_own_handler(restore_logging):
    first, second = io.StringIO(), io.StringIO()
    configure_logging("INFO", stream=first)
    configure_logging("WARNING", stream=second)
    ours = [h for h in logging.getLogger().handlers if getattr(h, "_aity_handler", False)]
    assert len(ours) == 1
    logging.getLogger("aity_web.x").warning("only once")
    logging.getLogger("aity_web.x").info("below the level")
    assert first.getvalue() == ""
    assert second.getvalue().count("only once") == 1
    assert "below the level" not in second.getvalue()


def test_configure_logging_routes_uvicorn_and_quiets_httpx(restore_logging):
    out = io.StringIO()
    logging.getLogger("uvicorn").addHandler(logging.StreamHandler(io.StringIO()))
    configure_logging("INFO", stream=out)
    logging.getLogger("uvicorn.error").info("Started server process")
    logging.getLogger("uvicorn.access").info("1.2.3.4 - GET / 200")
    logging.getLogger("httpx").info("HTTP Request: POST https://example.org")
    text = out.getvalue()
    assert 'logger=uvicorn.error msg="Started server process"' in text
    assert "GET / 200" not in text  # replaced by the request-ID middleware's line
    assert "HTTP Request" not in text
    assert logging.getLogger("uvicorn").handlers == []


# --- request ID middleware ---


@pytest.mark.parametrize("value, expected", [
    ("abc-123_x.y", "abc-123_x.y"), ("a" * 64, "a" * 64), ("a" * 65, None), ("", None),
    ("has space", None), ('quote"', None), ("new\nline", None),
])
def test_incoming_request_id_rules(value, expected):
    assert incoming_request_id(Headers({REQUEST_ID_HEADER: value})) == expected


@pytest.fixture
def app():
    return create_app(runtime=make_runtime())


@pytest.mark.asyncio
async def test_every_answer_gets_a_new_request_id(app):
    async with client_for(app) as c:
        first = await c.get("/api/v1/health")
        second = await c.get("/api/v1/nope")
    ids = [r.headers[REQUEST_ID_HEADER] for r in (first, second)]
    assert all(len(i) == 32 for i in ids) and ids[0] != ids[1]
    assert second.status_code == 404


@pytest.mark.asyncio
async def test_a_valid_caller_id_is_kept_and_a_bad_one_replaced(app):
    async with client_for(app) as c:
        kept = await c.get("/api/v1/health", headers={REQUEST_ID_HEADER: "caddy-42"})
        replaced = await c.get("/api/v1/health", headers={REQUEST_ID_HEADER: "x" * 100})
    assert kept.headers[REQUEST_ID_HEADER] == "caddy-42"
    assert replaced.headers[REQUEST_ID_HEADER] != "x" * 100


@pytest.mark.asyncio
async def test_origin_check_refusal_carries_an_id_too(app):
    async with client_for(app) as c:
        response = await c.post("/api/v1/auth/login", json={},
                                headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    assert REQUEST_ID_HEADER in response.headers


@pytest.mark.asyncio
async def test_request_line_and_inner_lines_share_the_id(app, caplog):
    caplog.set_level(logging.INFO)
    caplog.handler.addFilter(ContextFilter())
    async with client_for(app) as c:
        response = await c.post(
            "/api/v1/auth/login?next=secret-query",
            json={"username": "nobody", "password": PASSWORD},
            headers={REQUEST_ID_HEADER: "req-7"},
        )
    assert response.status_code == 401
    lines = [r for r in caplog.records if r.name == "aity_web.access"]
    assert len(lines) == 1
    assert lines[0].request_id == "req-7"
    assert lines[0].getMessage().startswith("POST /api/v1/auth/login status=401 ms=")
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("aity_web"))
    assert "secret-query" not in text and PASSWORD not in text
    assert request_id_var.get() is None  # reset after the request


@pytest.mark.asyncio
async def test_unhandled_error_line_keeps_the_request_id(caplog):
    caplog.set_level(logging.INFO)
    caplog.handler.addFilter(ContextFilter())
    app = create_app(runtime=make_runtime())

    @app.get("/api/v1/boom")
    async def boom():
        raise RuntimeError("secret detail")

    async with client_for(app, raise_app_exceptions=False) as c:
        response = await c.get("/api/v1/boom", headers={REQUEST_ID_HEADER: "req-500"})
    assert response.status_code == 500
    access = [r for r in caplog.records if r.name == "aity_web.access"]
    assert access and access[0].getMessage().startswith("GET /api/v1/boom status=500")
    unhandled = [r for r in caplog.records if "unhandled" in r.getMessage()]
    assert unhandled and unhandled[0].request_id == "req-500"
    request_id_var.set(None)


# --- job ID ---


@pytest.mark.asyncio
async def test_job_lines_carry_the_job_id_and_the_submitting_request_id(caplog):
    caplog.set_level(logging.INFO)
    caplog.handler.addFilter(ContextFilter())
    runner = JobRunner()
    await runner.start()
    seen: dict[str, str | None] = {}

    async def run():
        seen["job"] = job_id_var.get()
        seen["request"] = request_id_var.get()
        logging.getLogger("aity_web.services.test").info("inside the job")
        raise RuntimeError("boom")

    token = request_id_var.set("req-job")
    try:
        job = await runner.submit(
            user_id=uuid4(), session_id=uuid4(), kind="analysis", provider="anthropic",
            model="m", input_ids=(), document_ids=(), run=run,
        )
    finally:
        request_id_var.reset(token)
    await runner.wait_idle()
    await runner.shutdown()
    assert seen == {"job": str(job.job_id), "request": "req-job"}
    inside = [r for r in caplog.records if r.getMessage() == "inside the job"]
    assert inside[0].job_id == str(job.job_id) and inside[0].request_id == "req-job"
    assert job_id_var.get() is None  # the caller's context is untouched
