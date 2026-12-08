"""Prompt library: the registered prompt variants and helpers to render them."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from aity_web.llm.catalog import PromptProfile
from aity_web.llm.prompts.base import (
    ACTION_PARAMS,
    ALLOWED_PARAMS,
    DEFAULT_PARAMS,
    PromptAction,
    PromptActionError,
    PromptTemplate,
    PromptVariant,
    PromptVariantNotAvailableError,
    RenderedPrompt,
    UnknownPromptVariantError,
)
from aity_web.llm.prompts.default_analysis import DEFAULT_ANALYSIS
from aity_web.llm.prompts.default_comparison import DEFAULT_COMPARISON
from aity_web.llm.prompts.default_synthesis import DEFAULT_SYNTHESIS
from aity_web.llm.prompts.placeholders import EXTRACTION_V1, QA_V1
from aity_web.llm.prompts.retry import RETRY_SUFFIX, with_retry_suffix

PROMPT_VARIANTS: Mapping[str, PromptVariant] = MappingProxyType(
    {v.name: v for v in (DEFAULT_ANALYSIS, DEFAULT_COMPARISON, DEFAULT_SYNTHESIS, EXTRACTION_V1, QA_V1)}
)


def get_prompt_variant(name: str) -> PromptVariant:
    """Return a prompt variant by name or raise UnknownPromptVariantError."""
    try:
        return PROMPT_VARIANTS[name]
    except KeyError:
        raise UnknownPromptVariantError(
            f"unknown prompt variant {name!r} (known: {sorted(PROMPT_VARIANTS)})"
        ) from None


def available_variants(action: PromptAction | None = None) -> tuple[PromptVariant, ...]:
    """Variants a session can use (placeholders excluded), optionally of one action only."""
    return tuple(
        v for v in PROMPT_VARIANTS.values()
        if v.available and (action is None or v.action == action)
    )


def render_prompt(
    name: str,
    content: str,
    *,
    action: PromptAction = "analysis",
    profile: PromptProfile = "standard",
    **params: int,
) -> RenderedPrompt:
    """Render a prompt variant of the expected action; PromptActionError for another action."""
    variant = get_prompt_variant(name)
    if variant.action != action:
        raise PromptActionError(
            f"prompt variant {name!r} is a {variant.action} prompt, not a {action} prompt"
        )
    return variant.render(content, profile=profile, **params)


__all__ = [
    "ACTION_PARAMS",
    "ALLOWED_PARAMS",
    "DEFAULT_PARAMS",
    "PROMPT_VARIANTS",
    "RETRY_SUFFIX",
    "PromptAction",
    "PromptActionError",
    "PromptTemplate",
    "PromptVariant",
    "PromptVariantNotAvailableError",
    "RenderedPrompt",
    "UnknownPromptVariantError",
    "available_variants",
    "get_prompt_variant",
    "render_prompt",
    "with_retry_suffix",
]
