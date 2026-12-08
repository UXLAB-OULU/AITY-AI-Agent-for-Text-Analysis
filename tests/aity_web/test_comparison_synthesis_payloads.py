"""Comparison and synthesis payloads: provider schemas, normalising and issue checks (ADR-010 §4.3, §4.4)."""

from __future__ import annotations

import pytest

from aity_web.models import (
    COMPARISON_KEYWORDS_MAX,
    COMPARISON_TOPICS_MAX,
    SYNTHESIS_KEYWORDS_MAX,
    SYNTHESIS_TOPICS_MAX,
    LLMComparisonPayload,
    LLMSynthesisPayload,
    comparison_payload_issues,
    llm_comparison_payload_schema,
    llm_synthesis_payload_schema,
    normalize_comparison_payload,
    normalize_synthesis_payload,
    synthesis_payload_issues,
)

CMP = dict(
    summary="  Both cover quantum tools.\n\nA adds testing.  ",
    shared_keywords=["Qiskit", " qiskit", "", "cirq"],
    keywords_only_a=["testing"],
    keywords_only_b=["pennylane"],
    shared_topics=["Quantum Libraries", "quantum libraries ", "  "],
    topics_only_a=["Software Testing"],
    topics_only_b=[],
)
SYN = dict(synthesis=" One text. ", shared_keywords=["LLM", "llm", " "], shared_topics=["NLP", "nlp"])


def cmp(**kw) -> LLMComparisonPayload:
    return normalize_comparison_payload(LLMComparisonPayload(**{**CMP, **kw}))


def syn(**kw) -> LLMSynthesisPayload:
    return normalize_synthesis_payload(LLMSynthesisPayload(**{**SYN, **kw}))


# --- provider schemas ---


@pytest.mark.parametrize("schema_fn, title, fields", [
    (llm_comparison_payload_schema, "LLMComparisonPayload",
     ["summary", "shared_keywords", "keywords_only_a", "keywords_only_b",
      "shared_topics", "topics_only_a", "topics_only_b"]),
    (llm_synthesis_payload_schema, "LLMSynthesisPayload",
     ["synthesis", "shared_keywords", "shared_topics"]),
])
def test_provider_schema_is_self_contained(schema_fn, title, fields):
    schema = schema_fn()
    assert schema["title"] == title and schema["$schema"].endswith("2020-12/schema")
    assert schema["required"] == fields and schema["additionalProperties"] is False
    assert "$defs" not in schema and "description" not in schema  # no class docstring
    assert all("maxItems" not in schema["properties"][f] for f in fields)  # limits are checked, not sent
    schema["title"] = "changed"  # a fresh copy each call
    assert schema_fn()["title"] == title


# --- normalising (empty strings dropped silently, decided 2026-12-08) ---


def test_comparison_normalising():
    p = cmp()
    assert p.summary == "Both cover quantum tools.\n\nA adds testing."
    assert p.shared_keywords == ["qiskit", "cirq"]
    assert p.shared_topics == ["Quantum Libraries"]  # first spelling kept, empty dropped
    assert comparison_payload_issues(p) == []


def test_synthesis_normalising():
    p = syn()
    assert (p.synthesis, p.shared_keywords, p.shared_topics) == ("One text.", ["llm"], ["NLP"])
    assert synthesis_payload_issues(p) == []


# --- issues ---


def test_comparison_issues():
    p = cmp(
        summary="  ",
        shared_keywords=[f"k{i}" for i in range(COMPARISON_KEYWORDS_MAX + 1)],
        keywords_only_a=["K1", "solo"],
        topics_only_b=[f"T{i}" for i in range(COMPARISON_TOPICS_MAX + 1)],
        topics_only_a=["quantum libraries"],
    )
    issues = comparison_payload_issues(p)
    assert issues == [
        "summary is empty",
        f"shared_keywords: {COMPARISON_KEYWORDS_MAX + 1} (at most {COMPARISON_KEYWORDS_MAX})",
        f"topics_only_b: {COMPARISON_TOPICS_MAX + 1} (at most {COMPARISON_TOPICS_MAX})",
        "keyword 'k1' is in more than one of shared_keywords, keywords_only_a, keywords_only_b",
        "topic 'Quantum Libraries' is in more than one of shared_topics, topics_only_a, topics_only_b",
    ]


def test_comparison_lists_at_the_limit_are_fine():
    p = cmp(shared_keywords=[f"k{i}" for i in range(COMPARISON_KEYWORDS_MAX)],
            shared_topics=[f"T{i}" for i in range(COMPARISON_TOPICS_MAX)])
    assert comparison_payload_issues(p) == []


def test_synthesis_issues_and_empty_shared_lists():
    assert synthesis_payload_issues(syn(shared_keywords=[], shared_topics=[])) == []
    p = syn(synthesis=" ", shared_keywords=[f"k{i}" for i in range(SYNTHESIS_KEYWORDS_MAX + 1)],
            shared_topics=[f"T{i}" for i in range(SYNTHESIS_TOPICS_MAX + 1)])
    assert synthesis_payload_issues(p) == [
        "synthesis is empty",
        f"shared_keywords: {SYNTHESIS_KEYWORDS_MAX + 1} (at most {SYNTHESIS_KEYWORDS_MAX})",
        f"shared_topics: {SYNTHESIS_TOPICS_MAX + 1} (at most {SYNTHESIS_TOPICS_MAX})",
    ]
