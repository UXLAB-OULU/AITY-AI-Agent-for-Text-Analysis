"""The structured output the LLM generates for a synthesis of 2-5 analysis results, its
provider-facing JSON schema and its checks (ADR-010 §4.3, §4.4).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aity_web.models._payload_lists import normalize_keywords, normalize_labels, over_limit
from aity_web.models._provider_schema import provider_schema

SYNTHESIS_MAX_WORDS = 250  # asked for in the prompt, not checked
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


@lru_cache(maxsize=1)
def _schema_text() -> str:
    """Return the provider schema as cached JSON text."""
    return json.dumps(provider_schema(LLMSynthesisPayload, "LLMSynthesisPayload"), ensure_ascii=False)


def llm_synthesis_payload_schema() -> dict[str, Any]:
    """Return a fresh copy of the provider-facing schema."""
    return json.loads(_schema_text())


def normalize_synthesis_payload(payload: LLMSynthesisPayload) -> LLMSynthesisPayload:
    """Strip the text; strip, lowercase and de-duplicate keywords; strip and de-duplicate topic
    labels case-insensitively; empty strings are dropped.
    """
    return LLMSynthesisPayload(
        synthesis=payload.synthesis.strip(),
        shared_keywords=normalize_keywords(payload.shared_keywords),
        shared_topics=normalize_labels(payload.shared_topics),
    )


def synthesis_payload_issues(payload: LLMSynthesisPayload) -> list[str]:
    """List problems of a normalised payload (none means ok, any means partial); empty shared
    lists are fine.
    """
    issues = [] if payload.synthesis.strip() else ["synthesis is empty"]
    issues += over_limit({"shared_keywords": payload.shared_keywords}, SYNTHESIS_KEYWORDS_MAX)
    issues += over_limit({"shared_topics": payload.shared_topics}, SYNTHESIS_TOPICS_MAX)
    return issues
