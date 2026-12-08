"""Provider-call helpers shared by analyses, comparisons and syntheses: one call that never
raises, failure classification and a structured call that validates the output.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from aity_web.llm.errors import ProviderError
from aity_web.llm.prompts import RenderedPrompt
from aity_web.llm.providers.base import FinishReason, ProviderResponse
from aity_web.llm.registry import ModelHandle
from aity_web.llm.types import TokenUsage
from aity_web.models._result_rules import FailureKind, ResultStatus

log = logging.getLogger(__name__)

RAW_LOG_CHARS = 2000
"""Characters of raw model output written to the log when it cannot be used."""

P = TypeVar("P", bound=BaseModel)


async def call_model(
    handle: ModelHandle, api_key: str | None, prompt: RenderedPrompt, schema: dict[str, Any]
) -> tuple[ProviderResponse | None, Exception | None]:
    """Run the adapter and return its response or its exception instead of raising."""
    try:
        resp = await handle.complete(
            api_key=api_key,
            messages=list(prompt.messages),
            system_prompt=prompt.system_prompt,
            response_schema=schema,
        )
        return resp, None
    except Exception as exc:  # ProviderError from ModelHandle, or an unexpected error
        log.warning("%s/%s: provider call failed: %s", handle.provider, handle.model, exc, exc_info=True)
        return None, exc


def call_error_text(exc: Exception) -> str:
    """Return a sanitised error text for a failed provider call."""
    if isinstance(exc, ProviderError):
        return exc.user_message
    return f"provider call failed ({type(exc).__name__})"


def response_failure(resp: ProviderResponse) -> tuple[str, FailureKind] | None:
    """Return why a response cannot yield a payload and its failure kind, or None if it can."""
    if resp.finish_reason == "length":
        return "output hit the token limit", "length"
    if resp.finish_reason == "content_filter":
        return "the provider blocked the request or the output", "other"
    if resp.structured is None:
        log.warning("unparseable model output (%d chars): %s", len(resp.text), resp.text[:RAW_LOG_CHARS])
        return "output was not valid JSON", "invalid_json"
    return None


@dataclass(frozen=True, slots=True)
class CallResult(Generic[P]):
    """Outcome of one structured call, before it becomes a stored row."""

    status: ResultStatus
    payload: P | None = None
    issues: tuple[str, ...] = ()
    error: str | None = None
    failure_kind: FailureKind | None = None  # failed results only
    finish_reason: FinishReason | None = None  # None when no response came back
    usage: TokenUsage = field(default_factory=TokenUsage)

    @property
    def token_usage(self) -> TokenUsage | None:
        """Usage to store: None only when no response came back."""
        return self.usage if self.finish_reason is not None else None

    @property
    def stored_error(self) -> str | None:
        """Error to store: the failure, or the issues of a partial result."""
        if self.status == "partial":
            return "; ".join(self.issues)
        return self.error


async def structured_call(
    handle: ModelHandle,
    api_key: str | None,
    prompt: RenderedPrompt,
    *,
    payload_model: type[P],
    schema: dict[str, Any],
    normalize: Callable[[P], P],
    issues: Callable[[P], list[str]],
    what: str,
) -> CallResult[P]:
    """Call the model, then validate, normalise and check the output; never raises for the call.

    `what` names the schema in the error of a mismatching output ("comparison", "synthesis").
    """
    resp, call_error = await call_model(handle, api_key, prompt, schema)
    if call_error is not None:
        return CallResult(status="failed", error=call_error_text(call_error), failure_kind="other")
    assert resp is not None
    base: dict[str, Any] = dict(finish_reason=resp.finish_reason, usage=resp.usage)

    failure = response_failure(resp)
    if failure:
        error, kind = failure
        return CallResult(status="failed", error=error, failure_kind=kind, **base)

    try:
        payload = normalize(payload_model.model_validate(resp.structured))
    except ValidationError as exc:
        log.warning(
            "%s/%s: output does not validate as %s (%d errors): %s",
            handle.provider, handle.model, payload_model.__name__, exc.error_count(),
            resp.text[:RAW_LOG_CHARS],
        )
        return CallResult(
            status="failed",
            error=f"output does not match the {what} schema ({exc.error_count()} errors)",
            failure_kind="schema_mismatch",
            **base,
        )

    found = tuple(issues(payload))
    return CallResult(status="partial" if found else "ok", payload=payload, issues=found, **base)


__all__ = [
    "RAW_LOG_CHARS",
    "CallResult",
    "call_error_text",
    "call_model",
    "response_failure",
    "structured_call",
]
