"""The structured output the LLM generates for a comparison of two analysis results, its
provider-facing JSON schema and its checks (ADR-010 §4.3, §4.4).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aity_web.models._payload_lists import (
    in_several,
    normalize_keywords,
    normalize_labels,
    over_limit,
)
from aity_web.models._provider_schema import provider_schema

COMPARISON_SUMMARY_MAX_WORDS = 200  # asked for in the prompt, not checked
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


_KEYWORD_LISTS = ("shared_keywords", "keywords_only_a", "keywords_only_b")
_TOPIC_LISTS = ("shared_topics", "topics_only_a", "topics_only_b")


@lru_cache(maxsize=1)
def _schema_text() -> str:
    """Return the provider schema as cached JSON text."""
    return json.dumps(provider_schema(LLMComparisonPayload, "LLMComparisonPayload"), ensure_ascii=False)


def llm_comparison_payload_schema() -> dict[str, Any]:
    """Return a fresh copy of the provider-facing schema."""
    return json.loads(_schema_text())


def normalize_comparison_payload(payload: LLMComparisonPayload) -> LLMComparisonPayload:
    """Strip texts; strip, lowercase and de-duplicate keywords; strip and de-duplicate topic
    labels case-insensitively; empty strings are dropped.
    """
    data: dict[str, Any] = {"summary": payload.summary.strip()}
    data.update({name: normalize_keywords(getattr(payload, name)) for name in _KEYWORD_LISTS})
    data.update({name: normalize_labels(getattr(payload, name)) for name in _TOPIC_LISTS})
    return LLMComparisonPayload(**data)


def comparison_payload_issues(payload: LLMComparisonPayload) -> list[str]:
    """List problems of a normalised payload (none means ok, any means partial)."""
    keywords = {name: getattr(payload, name) for name in _KEYWORD_LISTS}
    topics = {name: getattr(payload, name) for name in _TOPIC_LISTS}
    issues = [] if payload.summary.strip() else ["summary is empty"]
    issues += over_limit(keywords, COMPARISON_KEYWORDS_MAX)
    issues += over_limit(topics, COMPARISON_TOPICS_MAX)
    issues += in_several(keywords, "keyword")
    issues += in_several(topics, "topic")
    return issues
