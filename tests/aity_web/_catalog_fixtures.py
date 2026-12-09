"""A test catalogue: the shipped models.json plus a second, inactive AITY Built-in model.

The shipped catalogue lists one Built-in model (W6: gemma3:4b removed), so tests of the
"catalogued but not the operator's active model" case (ADR-009) add one here.
"""

from __future__ import annotations

from aity_web.llm.catalog import ModelCatalog, load_catalog

#: An Ollama model that exists only in the test catalogue.
INACTIVE_OLLAMA_MODEL = "alt-model:4b"
INACTIVE_OLLAMA_DISPLAY_NAME = "Alt Model 4B"


def catalog_with_inactive_builtin_model() -> ModelCatalog:
    """Return the shipped catalogue with one more, non-default Ollama model."""
    data = load_catalog().model_dump(mode="json")
    data["providers"]["ollama"]["models"].append({
        "id": INACTIVE_OLLAMA_MODEL,
        "display_name": INACTIVE_OLLAMA_DISPLAY_NAME,
        "tier": "fast",
        "context_window": 16384,
        "prompt_profile": "small",
        "options": {"num_ctx": 16384, "structured_output_mode": "grammar"},
    })
    return ModelCatalog.model_validate(data)
