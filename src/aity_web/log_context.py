"""Logging setup: plain key=value lines carrying the request ID and job ID (docs/logging.md)."""

from __future__ import annotations

import logging
import sys
import time
from contextvars import ContextVar
from typing import Final, TextIO

LOG_LEVEL_ENV: Final = "AITY_LOG_LEVEL"
DEFAULT_LOG_LEVEL: Final = "INFO"
LOG_LEVELS: Final = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

request_id_var: ContextVar[str | None] = ContextVar("aity_request_id", default=None)
job_id_var: ContextVar[str | None] = ContextVar("aity_job_id", default=None)

# loggers that uvicorn configures itself; they are pointed at the root handler instead
_UVICORN_LOGGERS: Final = ("uvicorn", "uvicorn.error", "uvicorn.access")
_OUR_HANDLER: Final = "_aity_handler"  # marks the handler configure_logging added


class ContextFilter(logging.Filter):
    """Copies the current request ID and job ID onto every record (None when unset)."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Add `request_id` and `job_id` attributes; never drops a record."""
        record.request_id = request_id_var.get()
        record.job_id = job_id_var.get()
        return True


class KeyValueFormatter(logging.Formatter):
    """One line per record: ts, level, logger, request_id, job_id (when set) and msg."""

    converter = time.gmtime  # timestamps in UTC

    def format(self, record: logging.LogRecord) -> str:
        """Format the record; the message is quoted so spaces and quotes stay readable."""
        parts = [
            f"ts={self.formatTime(record, '%Y-%m-%dT%H:%M:%S')}.{int(record.msecs):03d}Z",
            f"level={record.levelname}",
            f"logger={record.name}",
        ]
        for key in ("request_id", "job_id"):
            value = getattr(record, key, None)
            if value:
                parts.append(f"{key}={value}")
        parts.append(f"msg={quote(record.getMessage())}")
        line = " ".join(parts)
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        if record.stack_info:
            line += "\n" + self.formatStack(record.stack_info)
        return line


def quote(text: str) -> str:
    """Double-quote a value; backslashes, quotes and line breaks are escaped."""
    escaped = (
        text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    )
    return f'"{escaped}"'


def parse_log_level(value: str | None) -> str:
    """Return an upper-case level name; empty means INFO; anything else is a ValueError."""
    text = (value or "").strip().upper()
    if not text:
        return DEFAULT_LOG_LEVEL
    if text not in LOG_LEVELS:
        raise ValueError(f"{LOG_LEVEL_ENV} must be one of {', '.join(LOG_LEVELS)}; got {value!r}")
    return text


def configure_logging(level: str = DEFAULT_LOG_LEVEL, *, stream: TextIO | None = None) -> None:
    """Send every log record to one stderr handler in key=value format (called once at startup)."""
    root = logging.getLogger()
    for old in [h for h in root.handlers if getattr(h, _OUR_HANDLER, False)]:
        root.removeHandler(old)  # calling it again replaces our handler, not adds a second
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(KeyValueFormatter())
    handler.addFilter(ContextFilter())
    setattr(handler, _OUR_HANDLER, True)
    root.addHandler(handler)
    root.setLevel(level)
    for name in _UVICORN_LOGGERS:  # uvicorn's own handlers would print a second format
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # the request-ID middleware logs requests
    for noisy in ("httpx", "httpcore"):  # one line per provider call at INFO, with URLs
        logging.getLogger(noisy).setLevel(logging.WARNING)


__all__ = [
    "DEFAULT_LOG_LEVEL",
    "LOG_LEVELS",
    "LOG_LEVEL_ENV",
    "ContextFilter",
    "KeyValueFormatter",
    "configure_logging",
    "job_id_var",
    "parse_log_level",
    "quote",
    "request_id_var",
]
