"""The structured output the LLM generates for a comparison of two analysis results (ADR-010 §4.3).

Only the shape lives here; normalising, issue checks and the provider-facing schema
come with the comparison service.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

COMPARISON_KEYWORDS_MAX = 10  # per list
COMPARISON_TOPICS_MAX = 6  # per list

_STRICT = ConfigDict(extra="forbid", frozen=True, strict=True)


class LLMComparisonPayload(BaseModel):
    """What the LLM generates for a comparison: a summary plus shared and one-sided keywords and topics."""

    model_config = _STRICT

    summary: str = Field(
        description=(
            "Two paragraphs, under 200 words: first what the two results share, "
            "then where they differ."
        )
    )
    shared_keywords: list[str] = Field(
        description=f"Keywords both results cover; at most {COMPARISON_KEYWORDS_MAX}."
    )
    keywords_only_a: list[str] = Field(
        description=f"Keywords only result A covers; at most {COMPARISON_KEYWORDS_MAX}."
    )
    keywords_only_b: list[str] = Field(
        description=f"Keywords only result B covers; at most {COMPARISON_KEYWORDS_MAX}."
    )
    shared_topics: list[str] = Field(
        description=f"Topic labels both results cover; at most {COMPARISON_TOPICS_MAX}."
    )
    topics_only_a: list[str] = Field(
        description=f"Topic labels only result A covers; at most {COMPARISON_TOPICS_MAX}."
    )
    topics_only_b: list[str] = Field(
        description=f"Topic labels only result B covers; at most {COMPARISON_TOPICS_MAX}."
    )
