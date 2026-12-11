# Model catalogue

The catalogue (`config/models.json`) lists which models AITY offers for each provider. It is written by hand.

- **Cloud entries** are maintained in the repository.
- **AITY Built-in entries** are controlled by the operator. The operator can point `AITY_MODELS_JSON` at their own copy of the file.
- Each provider has exactly one default model, and the default must be selectable.
- A model marked not selectable is hidden from new sessions but still resolves, so old results keep working.
- Each model can carry default options and a prompt profile. See [prompt variants](prompt-variants.md).
- Each model has a context window, and may have a word cap (`max_input_words`, set only for AITY Built-in). Together with the output cap they decide how much of a document is sent; see [input limits and truncation](truncation.md).

A change to the shipped file changes the cache key version (see [cache key](cache-key.md)).

## One Built-in model at a time

AITY Built-in runs a single model on the shared server. The operator picks it with `AITY_OLLAMA_MODEL` (default: the catalogue's default; on the server it is set in `.env`, see the [runbook](runbook.md)). The shipped file lists one Built-in model (`qwen3.5:4b`); switching to another means adding its entry, pulling it and restarting the service. Results made with a model that is no longer in the catalogue stay viewable but cannot be retried. Until the model is pulled the service starts, but the [readiness check](readiness.md) fails.

The Built-in entry carries the Ollama request options (context size, output cap 1024 tokens, 5 CPU threads, grammar mode); the server settings are in ADR-008 and [Ollama estimation shim](ollama-shim.md).

## What users see

`GET /api/v1/providers` lists every offered provider with its selectable models and marks one default per provider. AITY Built-in shows only the operator's active model. Each model shows its context window, word cap, character budget (`max_input_chars`) and latency hint. Options, prompt profiles, notes and smoke-test dates stay on the server. The list says whether a provider needs an API key; whether the user has saved one comes from the API key routes.

## Loading

The catalogue is loaded and validated at startup, so a broken file fails early rather than at the first analysis. To see what providers currently offer, see [model list fetching](model-list-fetching.md).
