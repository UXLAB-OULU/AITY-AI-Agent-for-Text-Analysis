"""The fixed JSON-only suffix a user-triggered retry adds to the system prompt (ADR-006 §4.10)."""

from __future__ import annotations

from dataclasses import replace

from aity_web.llm.prompts.base import RenderedPrompt

RETRY_SUFFIX = (
    "Return only one JSON object that matches the schema, with no text before or after it. "
    "Keep every text field short."
)


def with_retry_suffix(prompt: RenderedPrompt) -> RenderedPrompt:
    """Return the prompt with RETRY_SUFFIX appended to its system prompt, once."""
    system = prompt.system_prompt.rstrip()
    if system.endswith(RETRY_SUFFIX):
        return prompt
    joined = f"{system}\n\n{RETRY_SUFFIX}" if system else RETRY_SUFFIX
    return replace(prompt, system_prompt=joined)


__all__ = ["RETRY_SUFFIX", "with_retry_suffix"]
