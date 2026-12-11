"""The providers and models a user may pick for a new analysis."""

from __future__ import annotations

from fastapi import APIRouter

from aity_web.api.deps import CurrentUser, RegistryDep
from aity_web.llm.registry import LLMProviderRegistry
from aity_web.models.analysis_payload import llm_analysis_payload_schema
from aity_web.models.api import ErrorOut, ModelOut, ProviderOut
from aity_web.services.analysis_service import ANALYSIS_PROMPT_VARIANT
from aity_web.services.truncation import max_input_chars

router = APIRouter(prefix="/providers", tags=["providers"], responses={401: {"model": ErrorOut}})


@router.get("", response_model=list[ProviderOut])
async def list_providers(user: CurrentUser, registry: RegistryDep) -> list[ProviderOut]:
    """List the offered providers and their models; AITY Built-in shows only its active model."""
    return [_provider_out(registry, name) for name in registry.names()]


def _provider_out(registry: LLMProviderRegistry, name: str) -> ProviderOut:
    """One provider from the catalogue; a pinned provider's single model is its default.

    max_input_chars is computed for the analysis prompt with the model's prompt profile.
    """
    pinned = registry.pinned_model(name) is not None
    schema = llm_analysis_payload_schema()
    return ProviderOut(
        name=name,
        display_name=registry.catalog.provider(name).display_name,
        requires_api_key=registry.requires_api_key(name),
        models=[
            ModelOut(
                id=m.id, display_name=m.display_name, tier=m.tier,
                default=pinned or m.default, context_window=m.context_window,
                max_input_words=m.max_input_words,
                max_input_chars=max_input_chars(
                    registry.create(name, m.id), ANALYSIS_PROMPT_VARIANT, schema
                ),
                latency_hint=m.latency_hint,
            )
            for m in registry.offered_models(name)
        ],
    )
