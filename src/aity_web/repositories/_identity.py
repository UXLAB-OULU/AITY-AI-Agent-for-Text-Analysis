"""The identity fields a user-triggered retry may not change (ADR-006 §4.10)."""

from __future__ import annotations

from pydantic import BaseModel

ANALYSIS_IDENTITY = (
    "analysis_id", "user_id", "session_id", "document_id", "provider", "model", "prompt_variant",
)
COMPARISON_IDENTITY = (
    "comparison_id", "user_id", "session_id", "analysis_a_id", "analysis_b_id",
    "provider", "model", "prompt_variant",
)
SYNTHESIS_IDENTITY = (
    "synthesis_id", "user_id", "session_id", "analysis_ids", "provider", "model", "prompt_variant",
)


def check_same_identity(stored: BaseModel, new: BaseModel, fields: tuple[str, ...]) -> None:
    """Raise ValueError if a replacement changes any identity field of the stored row."""
    changed = [f for f in fields if getattr(stored, f) != getattr(new, f)]
    if changed:
        raise ValueError(f"a replacement may not change {', '.join(changed)}")
