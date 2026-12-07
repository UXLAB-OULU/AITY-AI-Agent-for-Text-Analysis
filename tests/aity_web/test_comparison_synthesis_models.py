"""Tests for the comparison and synthesis domain models (ADR-010 §4.3, §4.6, §4.7)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from aity_web.models import (
    FAILURE_KINDS,
    RETRYABLE_FAILURE_KINDS,
    ComparisonResult,
    LLMComparisonPayload,
    LLMSynthesisPayload,
    SustainabilityComparison,
    SustainabilitySum,
    SynthesisResult,
)

T0 = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)

COMPARISON_PAYLOAD = {
    "summary": "Both cover X.\n\nOnly A covers Y.",
    "shared_keywords": ["x"], "keywords_only_a": ["y"], "keywords_only_b": [],
    "shared_topics": ["Topic X"], "topics_only_a": [], "topics_only_b": ["Topic Z"],
}
SYNTHESIS_PAYLOAD = {"synthesis": "Together they cover X.", "shared_keywords": ["x"],
                     "shared_topics": ["Topic X"]}
VERDICT = {"more_energy": "B", "more_co2e": "B", "energy_difference_kwh": 1e-4,
           "co2e_difference_kg": 2e-5}
SUM = {"energy_kwh": 3e-4, "co2e_kg": 5e-5, "sources": ["aity_cpu_model", "ecologits"]}


def comparison(**kw) -> ComparisonResult:
    data = dict(
        comparison_id=uuid4(), session_id=uuid4(), user_id=uuid4(),
        analysis_a_id=uuid4(), analysis_b_id=uuid4(),
        provider="anthropic", model="claude-haiku-5-5", prompt_variant="default_comparison",
        payload=COMPARISON_PAYLOAD, token_usage={"prompt_tokens": 900, "output_tokens": 300},
        sustainability=VERDICT, status="ok", created_at=T0, finished_at=T0 + timedelta(seconds=3),
    )
    data.update(kw)
    return ComparisonResult(**data)


def synthesis(**kw) -> SynthesisResult:
    data = dict(
        synthesis_id=uuid4(), session_id=uuid4(), user_id=uuid4(),
        analysis_ids=[uuid4(), uuid4(), uuid4()],
        provider="ollama", model="qwen3.5:4b", prompt_variant="default_synthesis",
        payload=SYNTHESIS_PAYLOAD, token_usage={"prompt_tokens": 1500, "output_tokens": 400},
        sustainability=SUM, status="ok", created_at=T0, finished_at=T0 + timedelta(seconds=40),
    )
    data.update(kw)
    return SynthesisResult(**data)


# --- failure kinds -----------------------------------------------------------------------


def test_failure_kinds_and_the_retryable_ones():
    assert FAILURE_KINDS == ("invalid_json", "schema_mismatch", "length", "other")
    assert RETRYABLE_FAILURE_KINDS == {"invalid_json", "schema_mismatch", "length"}


# --- payloads ----------------------------------------------------------------------------


def test_payloads_validate_and_are_strict():
    assert LLMComparisonPayload.model_validate(COMPARISON_PAYLOAD).keywords_only_a == ["y"]
    assert LLMSynthesisPayload.model_validate(SYNTHESIS_PAYLOAD).shared_topics == ["Topic X"]
    with pytest.raises(ValidationError):
        LLMComparisonPayload.model_validate({**COMPARISON_PAYLOAD, "notes": "x"})
    with pytest.raises(ValidationError):
        LLMSynthesisPayload.model_validate({**SYNTHESIS_PAYLOAD, "shared_keywords": "x"})
    missing = dict(COMPARISON_PAYLOAD)
    del missing["topics_only_b"]
    with pytest.raises(ValidationError):
        LLMComparisonPayload.model_validate(missing)


def test_list_limits_are_issues_not_schema_errors():
    # over-long lists still validate; the service reports them as issues (partial)
    LLMComparisonPayload.model_validate({**COMPARISON_PAYLOAD, "shared_keywords": ["k"] * 11})
    LLMSynthesisPayload.model_validate({**SYNTHESIS_PAYLOAD, "shared_topics": ["t"] * 7})


# --- sustainability ------------------------------------------------------------------------


def test_comparison_verdict():
    v = SustainabilityComparison(**VERDICT, no_estimate_inputs=["A"])
    assert v.more_energy == "B" and v.no_estimate_inputs == ["A"]
    SustainabilityComparison(more_energy="equal", more_co2e="equal",
                             energy_difference_kwh=0, co2e_difference_kg=0,
                             no_estimate_inputs=["A", "B"])


@pytest.mark.parametrize("kw", [
    {"more_energy": "equal"},                 # equal needs a zero difference
    {"energy_difference_kwh": 0},             # zero difference needs equal
    {"co2e_difference_kg": -1.0},
    {"more_co2e": "C"},
    {"no_estimate_inputs": ["B", "A"]},       # not sorted
    {"no_estimate_inputs": ["A", "A"]},
    {"no_estimate_inputs": ["1"]},
])
def test_comparison_verdict_rejects(kw):
    with pytest.raises(ValidationError):
        SustainabilityComparison(**{**VERDICT, **kw})


def test_synthesis_sum():
    s = SustainabilitySum(**SUM, no_estimate_inputs=["2", "5"])
    assert s.sources == ["aity_cpu_model", "ecologits"]
    SustainabilitySum(energy_kwh=0, co2e_kg=0, no_estimate_inputs=["1", "2"])  # nothing estimated


@pytest.mark.parametrize("kw", [
    {"energy_kwh": -1.0},
    {"sources": ["ecologits", "aity_cpu_model"]},
    {"sources": ["codecarbon"]},
    {"no_estimate_inputs": ["6"]},
    {"no_estimate_inputs": ["2", "1"]},
])
def test_synthesis_sum_rejects(kw):
    with pytest.raises(ValidationError):
        SustainabilitySum(**{**SUM, **kw})


# --- result rows ----------------------------------------------------------------------------


def test_valid_rows():
    c = comparison()
    assert c.analysis_ids == (c.analysis_a_id, c.analysis_b_id)
    assert c.config.prompt_variant == "default_comparison"
    s = synthesis()
    assert len(s.analysis_ids) == 3 and s.config.provider == "ollama"


@pytest.mark.parametrize("build", [comparison, synthesis])
def test_failed_rows_need_a_kind_and_may_keep_usage(build):
    row = build(status="failed", payload=None, error="output was not valid JSON",
                failure_kind="invalid_json")
    assert row.token_usage is not None
    row = build(status="failed", payload=None, token_usage=None,
                error="provider call failed (TimeoutError)", failure_kind="other")
    assert row.token_usage is None
    partial = build(status="partial", error="shared_keywords: 11 (max 10)")
    assert partial.failure_kind is None


ROW_ERRORS = [
    {"status": "ok", "error": "x"},
    {"status": "ok", "payload": None},
    {"status": "ok", "token_usage": None},
    {"status": "partial"},
    {"status": "failed", "error": "x", "failure_kind": "other"},           # payload still set
    {"status": "failed", "payload": None, "failure_kind": "other"},        # error missing
    {"status": "failed", "payload": None, "error": "x"},                   # failure_kind missing
    {"failure_kind": "length"},                                            # kind on an ok row
    {"status": "failed", "payload": None, "error": "x", "failure_kind": "timeout"},
    {"finished_at": T0 - timedelta(seconds=1)},
    {"schema_version": 2},
    {"provider": "berts"},
    {"prompt_variant": " "},
    {"created_at": datetime(2026, 12, 7, 10, 0)},                          # naive
]


@pytest.mark.parametrize("kw", ROW_ERRORS)
def test_comparison_rejects_inconsistent_rows(kw):
    with pytest.raises(ValidationError):
        comparison(**kw)


@pytest.mark.parametrize("kw", ROW_ERRORS)
def test_synthesis_rejects_inconsistent_rows(kw):
    with pytest.raises(ValidationError):
        synthesis(**kw)


def test_comparison_needs_two_different_inputs():
    a = uuid4()
    with pytest.raises(ValidationError, match="must differ"):
        comparison(analysis_a_id=a, analysis_b_id=a)
    with pytest.raises(ValidationError):
        comparison(sustainability={"energy_kwh": 1.0, "co2e_kg": 1.0})  # a sum is not a verdict


@pytest.mark.parametrize("n", [0, 1, 6])
def test_synthesis_takes_two_to_five_inputs(n):
    with pytest.raises(ValidationError):
        synthesis(analysis_ids=[uuid4() for _ in range(n)])


def test_synthesis_inputs_are_distinct_and_keep_their_order():
    a, b = uuid4(), uuid4()
    with pytest.raises(ValidationError, match="distinct"):
        synthesis(analysis_ids=[a, b, a])
    assert synthesis(analysis_ids=[b, a]).analysis_ids == (b, a)


def test_rows_are_frozen_and_times_utc():
    row = comparison(created_at=T0.astimezone(timezone(timedelta(hours=2))))
    assert row.created_at.tzinfo == timezone.utc
    with pytest.raises(ValidationError):
        row.status = "failed"
