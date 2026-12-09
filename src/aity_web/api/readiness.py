"""Readiness checks behind GET /health/ready (ADR-006 W6 line, ADR-009 amendment).

Four checks, run in parallel with a time limit each: the database answers `SELECT 1`,
the Ollama server answers `/api/tags`, the pinned AITY Built-in model is listed there,
and the uploads folder takes a file. A check reports "ok", "fail" or "skipped" (could not
or need not run); any "fail" makes the service not ready. Failures are logged by type only
and never reach the response.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from aity_web.llm.registry import LLMProviderRegistry
from aity_web.models.api import CheckStatus

log = logging.getLogger(__name__)

CHECK_TIMEOUT_S: Final = 2.0
"""Time limit of each check."""

Probe = Callable[[], Awaitable[None]]
"""A check that returns when it passes and raises when it fails."""

ModelLister = Callable[[], Awaitable[set[str]]]
"""Returns the model names the Ollama server has pulled."""


@dataclass(frozen=True)
class ReadinessReport:
    """The result of every check."""

    database: CheckStatus
    ollama: CheckStatus
    pinned_model: CheckStatus
    uploads_dir: CheckStatus

    @property
    def ready(self) -> bool:
        """True unless a check failed; skipped checks do not count."""
        return "fail" not in (self.database, self.ollama, self.pinned_model, self.uploads_dir)


class Readiness:
    """Runs the readiness checks; built at startup, the probes are injectable for tests."""

    def __init__(
        self,
        *,
        database: Probe,
        uploads_dir: Probe,
        ollama_models: ModelLister | None,
        pinned_model: str | None,
        timeout_s: float = CHECK_TIMEOUT_S,
    ) -> None:
        """Create the checks; ollama_models None means the catalogue offers no AITY Built-in."""
        self._database = database
        self._uploads_dir = uploads_dir
        self._ollama_models = ollama_models
        self._pinned_model = pinned_model
        self._timeout_s = timeout_s

    async def check(self) -> ReadinessReport:
        """Run all checks in parallel; the whole answer takes about one time limit at most."""
        database, uploads_dir, (ollama, pinned_model) = await asyncio.gather(
            self._run("database", self._database),
            self._run("uploads_dir", self._uploads_dir),
            self._check_ollama(),
        )
        return ReadinessReport(
            database=database, ollama=ollama, pinned_model=pinned_model, uploads_dir=uploads_dir
        )

    async def _check_ollama(self) -> tuple[CheckStatus, CheckStatus]:
        """Ollama reachable, then the pinned model listed; the model is skipped if Ollama fails."""
        if self._ollama_models is None:
            return "skipped", "skipped"
        try:
            names = await asyncio.wait_for(self._ollama_models(), self._timeout_s)
        except Exception as exc:  # unreachable, timeout, bad status or body
            log.warning("readiness: ollama failed (%s)", type(exc).__name__)
            return "fail", "skipped"
        if self._pinned_model is None:
            return "ok", "skipped"
        if _listed(self._pinned_model, names):
            return "ok", "ok"
        log.warning("readiness: pinned model %s is not pulled", self._pinned_model)
        return "ok", "fail"

    async def _run(self, name: str, probe: Probe) -> CheckStatus:
        """One probe with the time limit; any exception is a failure."""
        try:
            await asyncio.wait_for(probe(), self._timeout_s)
        except Exception as exc:
            log.warning("readiness: %s failed (%s)", name, type(exc).__name__)
            return "fail"
        return "ok"


def build_readiness(
    *, engine: AsyncEngine, uploads_root: Path, registry: LLMProviderRegistry
) -> Readiness:
    """The production checks: the app's engine, uploads folder and Ollama server."""
    offers_builtin = "ollama" in registry.names()
    pinned = registry.pinned_model("ollama") if offers_builtin else None
    base_url = getattr(registry.adapter("ollama"), "base_url", None) if offers_builtin else None
    return Readiness(
        database=lambda: database_probe(engine),
        uploads_dir=lambda: uploads_probe(uploads_root),
        ollama_models=(lambda: ollama_models(base_url)) if base_url else None,
        pinned_model=pinned.id if pinned is not None else None,
    )


async def database_probe(engine: AsyncEngine) -> None:
    """`SELECT 1` on a pooled connection."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def uploads_probe(root: Path) -> None:
    """Write and remove a small file in the uploads folder (a read-only mount fails here)."""
    await asyncio.to_thread(_write_and_remove, root)


async def ollama_models(
    base_url: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> set[str]:
    """Names of the models the Ollama server has pulled (`GET /api/tags`)."""
    async with httpx.AsyncClient(
        base_url=base_url, timeout=CHECK_TIMEOUT_S, transport=transport
    ) as client:
        response = await client.get("/api/tags")
        response.raise_for_status()
        models = response.json()["models"]
    return {name for m in models for name in (m.get("name"), m.get("model")) if name}


# --- helpers ---


def _write_and_remove(root: Path) -> None:
    """The blocking part of uploads_probe()."""
    if not root.is_dir():
        raise NotADirectoryError("the uploads folder is missing")
    probe = root / f".ready-{uuid4().hex}"
    probe.write_bytes(b"")
    probe.unlink()


def _listed(model: str, names: set[str]) -> bool:
    """True if Ollama lists the model; a name without a tag means ':latest'."""
    return model in names or (":" not in model and f"{model}:latest" in names)


__all__ = [
    "CHECK_TIMEOUT_S",
    "CheckStatus",
    "Readiness",
    "ReadinessReport",
    "build_readiness",
    "database_probe",
    "ollama_models",
    "uploads_probe",
]
