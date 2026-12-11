"""Prompt variant types, validation and rendering."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from string import Template
from types import MappingProxyType
from typing import Literal

from aity_web.llm.catalog import PromptProfile
from aity_web.llm.types import Message, user_message
from aity_web.models.analysis_payload import KEYWORDS_MAX, KEYWORDS_MIN, TOPICS_MAX, TOPICS_MIN
from aity_web.models.comparison_payload import (
    COMPARISON_KEYWORDS_MAX,
    COMPARISON_SUMMARY_MAX_WORDS,
    COMPARISON_TOPICS_MAX,
)
from aity_web.models.synthesis_payload import (
    SYNTHESIS_KEYWORDS_MAX,
    SYNTHESIS_MAX_WORDS,
    SYNTHESIS_TOPICS_MAX,
)

PromptStatus = Literal["active", "placeholder"]
PromptAction = Literal["analysis", "comparison", "synthesis"]

#: Parameters of an analysis template, with their defaults.
DEFAULT_PARAMS: Mapping[str, int] = MappingProxyType(
    {
        "max_summary_words": 200,
        "keywords_min": KEYWORDS_MIN,
        "keywords_max": KEYWORDS_MAX,
        "topics_min": TOPICS_MIN,
        "topics_max": TOPICS_MAX,
    }
)

#: Parameters each action's templates may use, with their defaults.
ACTION_PARAMS: Mapping[str, Mapping[str, int]] = MappingProxyType(
    {
        "analysis": DEFAULT_PARAMS,
        "comparison": MappingProxyType({
            "max_summary_words": COMPARISON_SUMMARY_MAX_WORDS,
            "keywords_max": COMPARISON_KEYWORDS_MAX,
            "topics_max": COMPARISON_TOPICS_MAX,
        }),
        "synthesis": MappingProxyType({
            "max_summary_words": SYNTHESIS_MAX_WORDS,
            "keywords_max": SYNTHESIS_KEYWORDS_MAX,
            "topics_max": SYNTHESIS_TOPICS_MAX,
        }),
    }
)

#: The placeholder that carries an action's content into the user template.
CONTENT_PARAM: Mapping[str, str] = MappingProxyType(
    {"analysis": "document", "comparison": "inputs", "synthesis": "inputs"}
)
_CONTENT_NAMES = frozenset(CONTENT_PARAM.values())

ALLOWED_PARAMS: frozenset[str] = frozenset(
    name for params in ACTION_PARAMS.values() for name in params
) | _CONTENT_NAMES

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class UnknownPromptVariantError(LookupError):
    """No prompt variant has this name."""


class PromptVariantNotAvailableError(LookupError):
    """The variant is a reserved placeholder with no prompt text yet."""


class PromptActionError(ValueError):
    """The variant belongs to another action than the caller expects."""


def _identifiers(text: str) -> set[str]:
    """$name / ${name} identifiers in a template; a stray '$' raises ValueError."""
    found: set[str] = set()
    for match in Template.pattern.finditer(text):
        if match.group("invalid") is not None:
            raise ValueError(f"invalid '$' at position {match.start()} (write $$ for a literal $)")
        name = match.group("named") or match.group("braced")
        if name:
            found.add(name)
    return found


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """A system and a user template with string.Template placeholders."""

    system: str
    user: str

    def __post_init__(self) -> None:
        """Check the placeholders; the variant checks them against its action."""
        names = self.identifiers()
        unknown = names - ALLOWED_PARAMS
        if unknown:
            raise ValueError(f"unknown template parameters: {sorted(unknown)}")
        in_system = _identifiers(self.system) & _CONTENT_NAMES
        if in_system:
            name = sorted(in_system)[0]
            raise ValueError(f"${name} belongs in the user template, not the system prompt")
        content = _identifiers(self.user) & _CONTENT_NAMES
        if len(content) != 1:
            raise ValueError("the user template must contain exactly one of $document or $inputs")

    def identifiers(self) -> set[str]:
        """Every placeholder name in the system and user templates."""
        return _identifiers(self.system) | _identifiers(self.user)


@dataclass(frozen=True, slots=True)
class RenderedPrompt:
    """Arguments for BaseProviderAdapter.complete() / ModelHandle.complete()."""

    variant: str
    profile: PromptProfile
    system_prompt: str
    messages: tuple[Message, ...]


@dataclass(frozen=True, slots=True)
class PromptVariant:
    """A named prompt: a standard template plus optional per-profile overrides."""

    name: str
    description: str
    status: PromptStatus = "active"
    template: PromptTemplate | None = None
    overrides: Mapping[str, PromptTemplate] = field(default_factory=dict)
    action: PromptAction = "analysis"  # not part of the fingerprint

    def __post_init__(self) -> None:
        if not _NAME_RE.match(self.name):
            raise ValueError(f"invalid prompt variant name {self.name!r}")
        if self.status == "active" and self.template is None:
            raise ValueError(f"{self.name}: an active variant needs a template")
        if self.status == "placeholder" and (self.template is not None or self.overrides):
            raise ValueError(f"{self.name}: a placeholder variant has no text")
        bad = set(self.overrides) - {"small"}
        if bad or "standard" in self.overrides:
            raise ValueError(f"{self.name}: unknown override profiles {sorted(bad)}")
        if self.action not in ACTION_PARAMS:
            raise ValueError(f"{self.name}: unknown action {self.action!r}")
        allowed = set(ACTION_PARAMS[self.action]) | {CONTENT_PARAM[self.action]}
        for tpl in ([self.template] if self.template else []) + list(self.overrides.values()):
            if CONTENT_PARAM[self.action] not in _identifiers(tpl.user):
                raise ValueError(
                    f"{self.name}: the user template must contain ${CONTENT_PARAM[self.action]}"
                )
            unknown = tpl.identifiers() - allowed
            if unknown:
                raise ValueError(
                    f"{self.name}: parameters {sorted(unknown)} are not used by {self.action} templates"
                )
        object.__setattr__(self, "overrides", MappingProxyType(dict(self.overrides)))

    @property
    def available(self) -> bool:
        """True for an active variant, false for a placeholder."""
        return self.status == "active"

    def template_for(self, profile: PromptProfile = "standard") -> PromptTemplate:
        """Override for `profile` if there is one, else the standard template."""
        if self.template is None:
            raise PromptVariantNotAvailableError(
                f"prompt variant {self.name!r} is a placeholder and cannot be used yet"
            )
        return self.overrides.get(profile, self.template)

    def render(
        self, content: str, *, profile: PromptProfile = "standard", **params: int
    ) -> RenderedPrompt:
        """Fill the template for a profile with the content ($document or $inputs) and parameters."""
        defaults = ACTION_PARAMS[self.action]
        unknown = set(params) - set(defaults)
        if unknown:
            raise ValueError(f"unknown prompt parameters: {sorted(unknown)}")
        values = {**defaults, **params}
        for key, value in values.items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{key} must be a positive int, got {value!r}")
        for lo, hi in (("keywords_min", "keywords_max"), ("topics_min", "topics_max")):
            if lo in values and values[lo] > values[hi]:
                raise ValueError(f"{lo} ({values[lo]}) is greater than {hi} ({values[hi]})")
        if not content.strip():
            raise ValueError(f"{CONTENT_PARAM[self.action]} is empty")

        tpl = self.template_for(profile)
        system = Template(tpl.system).substitute(values)
        user = Template(tpl.user).substitute({**values, CONTENT_PARAM[self.action]: content})
        return RenderedPrompt(
            variant=self.name,
            profile=profile if profile in self.overrides else "standard",
            system_prompt=system,
            messages=(user_message(user),),
        )

    def fingerprint(self) -> str:
        """Return a SHA-256 over every template of the variant."""
        h = hashlib.sha256(self.name.encode())
        templates: list[tuple[str, PromptTemplate]] = []
        if self.template is not None:
            templates.append(("standard", self.template))
        templates.extend(sorted(self.overrides.items()))
        for profile, tpl in templates:
            for part in (profile, tpl.system, tpl.user):
                h.update(b"\x00" + part.encode())
        return h.hexdigest()
