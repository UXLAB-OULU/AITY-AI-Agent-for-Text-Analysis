"""The structured output the LLM generates for a synthesis of 2-5 analysis results (ADR-010 §4.3).

Only the shape lives here; normalising, issue checks and the provider-facing schema
come with the synthesis service.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

SYNTHESIS_KEYWORDS_MAX = 10
SYNTHESIS_TOPICS_MAX = 6

_STRICT = ConfigDict(extra="forbid", frozen=True, strict=True)


class LLMSynthesisPayload(BaseModel):
    """What the LLM generates for a synthesis: one combined text plus shared keywords and topics."""

    model_config = _STRICT

    synthesis: str = Field(description="One combined text over all inputs, under 250 words.")
    shared_keywords: list[str] = Field(
        description=f"Keywords shared by at least two inputs; at most {SYNTHESIS_KEYWORDS_MAX}."
    )
    shared_topics: list[str] = Field(
        description=f"Topic labels shared by at least two inputs; at most {SYNTHESIS_TOPICS_MAX}."
    )
