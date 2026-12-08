"""Builds the self-contained JSON schema sent to providers from a strict payload model."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    """Replace $ref with the referenced definition and drop Pydantic's titles."""
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline(defs[node["$ref"].rsplit("/", 1)[-1]], defs)  # get from the top $defs
        return {k: _inline(v, defs) for k, v in node.items() if k not in ("$defs", "title")}
    if isinstance(node, list):
        return [_inline(item, defs) for item in node]
    return node


def _without_class_doc(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop the model-level description that Pydantic copies from the class docstring."""
    return {k: v for k, v in schema.items() if k != "description"}


def provider_schema(model: type[BaseModel], title: str) -> dict[str, Any]:
    """Return the model's JSON schema with $refs inlined, titles and class docstrings dropped."""
    raw = model.model_json_schema()
    defs = {name: _without_class_doc(d) for name, d in raw.get("$defs", {}).items()}
    body = _inline(_without_class_doc(raw), defs)
    return {"$schema": JSON_SCHEMA_DIALECT, "title": title, **body}
