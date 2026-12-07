"""Row rules shared by the stored analysis, comparison and synthesis results."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

ResultStatus = Literal["ok", "partial", "failed"]

# Why a failed row failed. The first three are broken outputs a user may retry
# (ADR-006 §4.10); "other" covers every other failure (provider error, content
# filter, anything unclassified) and is not retryable.
FailureKind = Literal["invalid_json", "schema_mismatch", "length", "other"]
FAILURE_KINDS: tuple[str, ...] = ("invalid_json", "schema_mismatch", "length", "other")
RETRYABLE_FAILURE_KINDS: frozenset[str] = frozenset({"invalid_json", "schema_mismatch", "length"})


def check_result_row(
    *,
    status: ResultStatus,
    payload: Any,
    token_usage: Any,
    error: str | None,
    failure_kind: FailureKind | None,
    created_at: datetime,
    finished_at: datetime,
) -> None:
    """Raise ValueError if the status, payload, usage, error, failure kind and times disagree.

    failed rows: no payload, an error and a failure_kind. ok and partial rows: a payload,
    token usage and no failure_kind; partial rows list their issues in error, ok rows have
    none. finished_at is never before created_at.
    """
    has_error = bool(error and error.strip())

    if status == "failed":
        if payload is not None:
            raise ValueError("failed rows carry no payload")
        if not has_error:
            raise ValueError("failed rows need an error")
        if failure_kind is None:
            raise ValueError("failed rows need a failure_kind")
    else:
        if failure_kind is not None:
            raise ValueError("failure_kind is set only on failed rows")
        if payload is None:
            raise ValueError(f"{status!r} rows need a payload")
        if token_usage is None:
            raise ValueError(f"{status!r} rows need token_usage")
        if status == "ok" and error is not None:
            raise ValueError("ok rows carry no error")
        if status == "partial" and not has_error:
            raise ValueError("partial rows need an error listing the payload issues")

    if finished_at < created_at:
        raise ValueError("finished_at is earlier than created_at")
