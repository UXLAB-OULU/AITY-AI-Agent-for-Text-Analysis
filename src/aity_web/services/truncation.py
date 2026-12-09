"""Fit a document's text into a model's input limits before the prompt is rendered (ADR-007).

Every analysis goes through fit_text(): the word cap (`max_input_words`, AITY Built-in only)
and the token budget of the model's context window, the smaller one applying. A text over
either limit keeps its beginning only, cut at the last paragraph break, else the last
sentence end, else the last whole word before the limit.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from aity_web.llm.prompts import render_prompt
from aity_web.llm.registry import ModelHandle
from aity_web.services.cache_key import count_words

CHARS_PER_TOKEN: Final = 2.5
"""Characters per token assumed for the token budget; a margin (English measured 3.6)."""

CHAT_TEMPLATE_TOKENS: Final = 64
"""Tokens reserved for the chat template the server wraps around the messages."""

DEFAULT_OUTPUT_TOKENS: Final = 8192
"""Output reserve when neither the catalogue nor the adapter names an output cap."""

MIN_KEEP_FRACTION: Final = 0.8
"""A paragraph break or sentence end counts only if it keeps this share of the limit."""

_PLACEHOLDER: Final = "x"

# A sentence end: . ! or ? with optional closing quotes or brackets, then whitespace.
_SENTENCE_END: Final = re.compile(r"[.!?][\"'”’)\]]*(?=\s)")
_WORD: Final = re.compile(r"\S+")


class InputBudgetError(ValueError):
    """The model's context window leaves no room for the document (a catalogue error)."""


@dataclass(frozen=True, slots=True)
class InputLimits:
    """What a document may use for one model; None means no limit of that kind."""

    max_words: int | None
    max_chars: int | None
    name: str  # shown in the warning: "(input limit of {name})"


@dataclass(frozen=True, slots=True)
class FitResult:
    """The text to send, the words it holds, the document's words and the warning if cut."""

    text: str
    used_words: int
    total_words: int
    warning: str | None

    @property
    def truncated(self) -> bool:
        """True if words were left out."""
        return self.warning is not None


def output_tokens(handle: ModelHandle) -> int:
    """Output cap of the model: catalogue option, else the adapter default, else 8192."""
    cap = handle.spec.options.get("max_output_tokens")
    if cap is None:
        cap = getattr(handle.adapter, "default_max_output_tokens", None)
    return int(cap) if cap else DEFAULT_OUTPUT_TOKENS


def prompt_overhead_chars(
    handle: ModelHandle, prompt_variant: str, schema: Mapping[str, Any]
) -> int:
    """Characters the prompt adds around the document: system and user templates, plus the
    schema when the model takes it in the prompt (structured_output_mode "prompt").

    Measured on the prompt as first sent; a retry's suffix is covered by the margins, so a
    retry cuts at the same place.
    """
    prompt = render_prompt(
        prompt_variant, _PLACEHOLDER, action="analysis", profile=handle.prompt_profile
    )
    chars = len(prompt.system_prompt) + sum(len(m["content"]) for m in prompt.messages)
    chars -= len(_PLACEHOLDER)
    if _structured_output_mode(handle) == "prompt":
        chars += len(json.dumps(dict(schema), indent=2))
    return chars


def max_input_chars(handle: ModelHandle, prompt_variant: str, schema: Mapping[str, Any]) -> int | None:
    """Characters of document text the token budget allows, or None without a context window.

    Budget = (context_window - output cap - CHAT_TEMPLATE_TOKENS) x CHARS_PER_TOKEN, minus the
    prompt overhead. Raises InputBudgetError if nothing is left.
    """
    window = handle.spec.context_window
    if window is None:
        return None
    tokens = window - output_tokens(handle) - CHAT_TEMPLATE_TOKENS
    chars = int(tokens * CHARS_PER_TOKEN) - prompt_overhead_chars(handle, prompt_variant, schema)
    if chars < 1:
        raise InputBudgetError(
            f"{handle.provider}/{handle.model}: the context window leaves no room for the document"
        )
    return chars


def input_limits(
    handle: ModelHandle, prompt_variant: str, schema: Mapping[str, Any], *, name: str
) -> InputLimits:
    """The word cap and character budget of a model for one prompt variant."""
    return InputLimits(
        max_words=handle.spec.max_input_words,
        max_chars=max_input_chars(handle, prompt_variant, schema),
        name=name,
    )


def fit_text(text: str, limits: InputLimits) -> FitResult:
    """Keep the beginning of `text` that fits the limits; the cut is described by the warning.

    `text` is the stored (cleaned) document text. Not over any limit: returned unchanged.
    """
    total = count_words(text)
    limit = _limit_position(text, limits)
    if limit is None:
        return FitResult(text=text, used_words=total, total_words=total, warning=None)

    kept = text[: _cut_position(text, limit)].rstrip()
    used = count_words(kept)
    if used >= total:  # only trailing whitespace was over the limit
        return FitResult(text=kept, used_words=total, total_words=total, warning=None)
    return FitResult(
        text=kept, used_words=used, total_words=total,
        warning=truncation_warning(used, total, limits.name),
    )


def truncation_warning(used: int, total: int, name: str) -> str:
    """The warning stored on a truncated row (ADR-007 decision 28)."""
    return (
        f"Only the first {used:,} of {total:,} words were analysed; "
        f"the last {total - used:,} words were left out (input limit of {name})."
    )


# --- helpers ---


def _structured_output_mode(handle: ModelHandle) -> str | None:
    """The catalogue's structured_output_mode, else the adapter default (Ollama only)."""
    mode = handle.spec.options.get("structured_output_mode")
    return mode or getattr(handle.adapter, "default_structured_output_mode", None)


def _limit_position(text: str, limits: InputLimits) -> int | None:
    """Character position where the text must end at the latest, or None if it fits."""
    positions: list[int] = []
    if limits.max_chars is not None and len(text) > limits.max_chars:
        positions.append(limits.max_chars)
    if limits.max_words is not None:
        end_of_last_allowed = 0
        for i, match in enumerate(_WORD.finditer(text), start=1):
            if i > limits.max_words:  # a word beyond the cap exists
                positions.append(end_of_last_allowed)
                break
            end_of_last_allowed = match.end()
    return min(positions) if positions else None


def _cut_position(text: str, limit: int) -> int:
    """Last paragraph break, else last sentence end, else last word end at or before `limit`.

    Breaks and sentence ends before MIN_KEEP_FRACTION of the limit are ignored.
    """
    floor = int(limit * MIN_KEEP_FRACTION)

    paragraph = text.rfind("\n\n", floor, limit)
    if paragraph > 0 and text[:paragraph].strip():
        return paragraph

    sentence_end = None
    for match in _SENTENCE_END.finditer(text, floor, limit + 1):
        if match.end() <= limit:
            sentence_end = match.end()
    if sentence_end is not None and text[:sentence_end].strip():
        return sentence_end

    if limit >= len(text) or text[limit].isspace():
        return limit
    start_of_word = limit
    while start_of_word > 0 and not text[start_of_word - 1].isspace():
        start_of_word -= 1
    return start_of_word if text[:start_of_word].strip() else limit  # one giant word: hard cut


__all__ = [
    "CHARS_PER_TOKEN",
    "CHAT_TEMPLATE_TOKENS",
    "DEFAULT_OUTPUT_TOKENS",
    "FitResult",
    "InputBudgetError",
    "InputLimits",
    "MIN_KEEP_FRACTION",
    "fit_text",
    "input_limits",
    "max_input_chars",
    "output_tokens",
    "prompt_overhead_chars",
    "truncation_warning",
]
