"""fit_text() and the input limits of a model (ADR-007 §4, decisions 25-28)."""

from __future__ import annotations

import json
from typing import ClassVar

import pytest

from aity_web.llm.catalog import load_catalog
from aity_web.llm.prompts import render_prompt
from aity_web.llm.providers.base import BaseProviderAdapter
from aity_web.llm.registry import ModelHandle, build_default_registry
from aity_web.models.analysis_payload import llm_analysis_payload_schema
from aity_web.services.cache_key import clean_text, count_words
from aity_web.services.truncation import (
    CHARS_PER_TOKEN,
    CHAT_TEMPLATE_TOKENS,
    DEFAULT_OUTPUT_TOKENS,
    InputBudgetError,
    InputLimits,
    fit_text,
    input_limits,
    max_input_chars,
    output_tokens,
    prompt_overhead_chars,
    truncation_warning,
)

SCHEMA = llm_analysis_payload_schema()


def limits(words=None, chars=None, name="Test Model") -> InputLimits:
    return InputLimits(max_words=words, max_chars=chars, name=name)


def words(n: int, start: int = 0) -> str:
    """n distinct words, no punctuation: w0 w1 w2 ..."""
    return " ".join(f"w{i}" for i in range(start, start + n))


def handle(provider: str, model: str, **update) -> ModelHandle:
    """A handle on the shipped catalogue entry, with fields changed by `update`."""
    registry = build_default_registry()
    real = registry.create(provider, model)
    return ModelHandle(provider, real.spec.model_copy(update=update), real.adapter)


# --- fit_text: nothing to cut ---


@pytest.mark.parametrize("lim", [limits(), limits(words=10), limits(chars=1000), limits(10, 1000)])
def test_text_within_the_limits_is_unchanged(lim):
    text = "One two three.\n\nFour five six seven eight nine ten."
    fit = fit_text(text, lim)
    assert fit.text == text and fit.warning is None and not fit.truncated
    assert fit.used_words == fit.total_words == 10


def test_only_trailing_whitespace_over_the_character_limit_is_not_a_cut():
    fit = fit_text("alpha beta   ", limits(chars=10))
    assert fit.text == "alpha beta" and fit.warning is None and fit.used_words == 2


# --- fit_text: where the cut falls (decision 26) ---


def test_cut_at_the_last_paragraph_break_before_the_word_cap():
    text = f"{words(90)}.\n\n{words(5, 90)}.\n\n{words(20, 95)}"
    fit = fit_text(text, limits(words=100))
    assert fit.text == f"{words(90)}.\n\n{words(5, 90)}."
    assert (fit.used_words, fit.total_words) == (95, 115)


def test_a_paragraph_break_below_80_percent_is_ignored_for_the_sentence_end():
    text = f"{words(10)}\n\n{words(85, 10)}. {words(20, 95)}"
    fit = fit_text(text, limits(words=100))
    assert fit.text == f"{words(10)}\n\n{words(85, 10)}."
    assert fit.used_words == 95


@pytest.mark.parametrize("ending", ['."', ".)", "!]", "?”", ".’"])
def test_sentence_end_may_carry_closing_quotes_and_brackets(ending):
    text = f"{words(90)}{ending} {words(30, 90)}"
    fit = fit_text(text, limits(words=100))
    assert fit.text == f"{words(90)}{ending}"


def test_a_decimal_point_is_not_a_sentence_end():
    text = f"{words(85)}. {words(10, 85)} 3.5 {words(20, 95)}"
    assert fit_text(text, limits(words=100)).text == f"{words(85)}."


def test_no_break_and_no_sentence_end_cuts_at_the_word_cap():
    text = words(150)
    fit = fit_text(text, limits(words=100))
    assert fit.text == words(100) and fit.used_words == 100


def test_a_sentence_end_below_80_percent_is_ignored_too():
    text = f"{words(10)}. {words(140, 10)}"
    assert fit_text(text, limits(words=100)).text == f"{words(10)}. {words(90, 10)}"


def test_the_character_limit_never_splits_a_word():
    text = "alpha beta gamma delta"
    fit = fit_text(text, limits(chars=13))  # ends inside "gamma"
    assert fit.text == "alpha beta" and fit.used_words == 2


def test_one_word_longer_than_the_limit_is_cut_hard():
    fit = fit_text("x" * 50 + " tail", limits(chars=20))
    assert fit.text == "x" * 20 and fit.used_words == 1 and fit.truncated


def test_the_smaller_limit_applies():
    text = words(200)  # "w0 w1 ..." - 100 words end at character 389
    by_words = fit_text(text, limits(words=100, chars=10_000))
    by_chars = fit_text(text, limits(words=150, chars=100))
    assert by_words.used_words == 100
    assert by_chars.used_words < 100 and len(by_chars.text) <= 100


def test_output_is_a_clean_prefix_and_the_same_on_every_run():
    text = clean_text(f"{words(60)}.\n\n\n{words(60, 60)}\n")
    first = fit_text(text, limits(words=100))
    assert text.startswith(first.text) and clean_text(first.text) == first.text
    assert fit_text(text, limits(words=100)) == first  # a retry repeats the cut


# --- the warning (decision 28) ---


def test_warning_text_has_thousands_separators():
    assert truncation_warning(5000, 7240, "AITY Built-in") == (
        "Only the first 5,000 of 7,240 words were analysed; "
        "the last 2,240 words were left out (input limit of AITY Built-in)."
    )


def test_warning_counts_the_words_left_out():
    fit = fit_text(words(130), limits(words=100, name="GPT-5.4 nano"))
    assert fit.warning == truncation_warning(100, 130, "GPT-5.4 nano")
    assert fit.total_words == count_words(words(130))


# --- limits of a model (decisions 25, 27) ---


def test_output_cap_from_the_catalogue_else_the_adapter():
    assert output_tokens(handle("ollama", "qwen3.5:4b")) == 1024
    assert output_tokens(handle("gemini", "gemini-3.5-flash-lite")) == 8192


class _NoCapAdapter(BaseProviderAdapter):
    name = "gemini"
    requires_api_key = True
    default_max_output_tokens: ClassVar[int | None] = None

    async def complete(self, **kwargs):  # pragma: no cover - never called
        raise AssertionError


def test_output_cap_falls_back_to_8192():
    spec = load_catalog().model("gemini", "gemini-3.5-flash-lite")
    assert output_tokens(ModelHandle("gemini", spec, _NoCapAdapter())) == DEFAULT_OUTPUT_TOKENS


def test_overhead_is_the_prompt_without_the_document():
    h = handle("gemini", "gemini-3.5-flash-lite")
    prompt = render_prompt("default_analysis", "DOC", action="analysis", profile="standard")
    rendered = len(prompt.system_prompt) + sum(len(m["content"]) for m in prompt.messages)
    assert prompt_overhead_chars(h, "default_analysis", SCHEMA) == rendered - 3


def test_schema_counts_only_in_prompt_mode():
    grammar = handle("ollama", "qwen3.5:4b")
    prompt_mode = handle(
        "ollama", "qwen3.5:4b",
        options={**grammar.spec.options, "structured_output_mode": "prompt"},
    )
    extra = prompt_overhead_chars(prompt_mode, "default_analysis", SCHEMA) - \
        prompt_overhead_chars(grammar, "default_analysis", SCHEMA)
    assert extra == len(json.dumps(SCHEMA, indent=2))


def test_character_budget_formula():
    h = handle("ollama", "qwen3.5:4b")
    tokens = 16384 - 1024 - CHAT_TEMPLATE_TOKENS
    expected = int(tokens * CHARS_PER_TOKEN) - prompt_overhead_chars(h, "default_analysis", SCHEMA)
    assert max_input_chars(h, "default_analysis", SCHEMA) == expected


def test_no_context_window_means_no_character_limit():
    h = handle("gemini", "gemini-3.5-flash-lite", context_window=None)
    assert max_input_chars(h, "default_analysis", SCHEMA) is None
    lim = input_limits(h, "default_analysis", SCHEMA, name="x")
    assert (lim.max_words, lim.max_chars) == (None, None)


def test_a_window_without_room_for_the_document_is_a_catalogue_error():
    h = handle("gemini", "gemini-3.5-flash-lite", context_window=8192 + CHAT_TEMPLATE_TOKENS + 10)
    with pytest.raises(InputBudgetError):
        max_input_chars(h, "default_analysis", SCHEMA)


def test_every_shipped_model_leaves_room_for_a_document():
    registry = build_default_registry()
    for provider in registry.names():
        for spec in registry.offered_models(provider):
            h = registry.create(provider, spec.id)
            assert (max_input_chars(h, "default_analysis", SCHEMA) or 1) > 10_000


def test_built_in_limits_word_cap_binds_for_english():
    """5,000 English words (~6.5 characters each with the space) stay under the ~37.9k budget."""
    lim = input_limits(handle("ollama", "qwen3.5:4b"), "default_analysis", SCHEMA, name="AITY Built-in")
    assert lim.max_words == 5000
    assert 6.5 * 5000 < lim.max_chars < (16384 - 1024 - CHAT_TEMPLATE_TOKENS) * CHARS_PER_TOKEN
