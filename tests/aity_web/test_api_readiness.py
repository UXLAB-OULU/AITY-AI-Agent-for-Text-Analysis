"""GET /health/ready (W6 group E): every failing check gives 503 with only that check marked."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from aity_web.api import create_app
from aity_web.api.readiness import (
    Readiness,
    build_readiness,
    ollama_models,
    uploads_probe,
)
from aity_web.api.settings import Settings
from aity_web.llm.registry import build_default_registry

from _api_fixtures import client_for, make_runtime

pytestmark = pytest.mark.asyncio

PINNED = "qwen3.5:4b"
OK = {"database": "ok", "ollama": "ok", "pinned_model": "ok", "uploads_dir": "ok"}


async def _ok() -> None:
    return None


async def _boom() -> None:
    raise OSError("secret detail /srv/aity/uploads")


async def _hang() -> None:
    await asyncio.sleep(10)


async def _models() -> set[str]:
    return {PINNED, "other:1b"}


def readiness(**kw) -> Readiness:
    args = dict(database=_ok, uploads_dir=_ok, ollama_models=_models, pinned_model=PINNED,
                timeout_s=0.05)
    args.update(kw)
    return Readiness(**args)


async def get_ready(ready: Readiness | None) -> httpx.Response:
    app = create_app(Settings(), runtime=make_runtime(readiness=ready))
    async with client_for(app) as client:  # no login: a probe for deploy.yml
        return await client.get("/api/v1/health/ready")


async def test_all_checks_pass():
    response = await get_ready(readiness())
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": OK}


@pytest.mark.parametrize("check, kw", [
    ("database", {"database": _boom}),
    ("database", {"database": _hang}),          # time limit
    ("uploads_dir", {"uploads_dir": _boom}),
    ("pinned_model", {"ollama_models": lambda: _set({"other:1b"})}),
])
async def test_one_failing_check_is_503_with_only_that_check_failed(check, kw):
    response = await get_ready(readiness(**kw))
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {**OK, check: "fail"}}
    assert "secret" not in response.text


async def _set(names: set[str]) -> set[str]:
    return names


@pytest.mark.parametrize("ollama", [_boom, _hang])
async def test_ollama_down_fails_ollama_and_skips_the_model(ollama):
    response = await get_ready(readiness(ollama_models=ollama))
    assert response.status_code == 503
    assert response.json()["checks"] == {**OK, "ollama": "fail", "pinned_model": "skipped"}


async def test_no_built_in_in_the_catalogue_skips_both_ollama_checks():
    response = await get_ready(readiness(ollama_models=None, pinned_model=None))
    assert response.status_code == 200
    assert response.json()["checks"] == {**OK, "ollama": "skipped", "pinned_model": "skipped"}


async def test_failures_are_logged_by_type_only(caplog):
    await get_ready(readiness(database=_boom))
    assert "database failed (OSError)" in caplog.text
    assert "secret detail" not in caplog.text


async def test_a_runtime_without_checks_is_not_ready():
    response = await get_ready(None)
    assert response.status_code == 503
    assert set(response.json()["checks"].values()) == {"fail"}


async def test_checks_run_in_parallel():
    slow = readiness(database=lambda: asyncio.sleep(0.03), uploads_dir=lambda: asyncio.sleep(0.03),
                     ollama_models=lambda: _sleep_then_models(0.03), timeout_s=1.0)
    loop = asyncio.get_running_loop()
    start = loop.time()
    report = await slow.check()
    assert report.ready and loop.time() - start < 0.08


async def _sleep_then_models(s: float) -> set[str]:
    await asyncio.sleep(s)
    return {PINNED}


async def test_liveness_is_unchanged():
    app = create_app(Settings(), runtime=make_runtime(readiness=readiness(database=_boom)))
    async with client_for(app) as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


# --- the production probes ---


async def test_uploads_probe_writes_and_removes_a_file(tmp_path: Path):
    await uploads_probe(tmp_path)
    assert list(tmp_path.iterdir()) == []


async def test_uploads_probe_fails_without_the_folder(tmp_path: Path):
    with pytest.raises(NotADirectoryError):
        await uploads_probe(tmp_path / "missing")


def _tags(body: dict, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(status, content=json.dumps(body))
    return httpx.MockTransport(handler)


async def test_ollama_models_reads_api_tags():
    body = {"models": [{"name": "qwen3.5:4b", "model": "qwen3.5:4b"}, {"name": "x:latest"}]}
    names = await ollama_models("http://ollama:11434", transport=_tags(body))
    assert names == {"qwen3.5:4b", "x:latest"}


async def test_ollama_models_raises_on_an_error_status():
    with pytest.raises(httpx.HTTPStatusError):
        await ollama_models("http://ollama:11434", transport=_tags({}, status=500))


@pytest.mark.parametrize("pinned, listed, expected", [
    ("qwen3.5", {"qwen3.5:latest"}, "ok"),       # no tag means :latest
    ("qwen3.5:4b", {"qwen3.5:latest"}, "fail"),
])
async def test_pinned_model_tag_rule(pinned, listed, expected):
    report = await readiness(pinned_model=pinned, ollama_models=lambda: _set(listed)).check()
    assert report.pinned_model == expected


async def test_build_readiness_uses_the_registry_pin_and_ollama_url(tmp_path: Path, monkeypatch):
    seen: list[str] = []

    async def fake_models(base_url: str) -> set[str]:
        seen.append(base_url)
        return {PINNED}

    async def fake_db(engine) -> None:
        return None

    import aity_web.api.readiness as mod
    monkeypatch.setattr(mod, "ollama_models", fake_models)
    monkeypatch.setattr(mod, "database_probe", fake_db)
    registry = build_default_registry(ollama_base_url="http://ollama.test:11434")
    ready = build_readiness(engine=None, uploads_root=tmp_path, registry=registry)  # type: ignore[arg-type]
    report = await ready.check()
    assert report.ready and report.pinned_model == "ok"
    assert seen == ["http://ollama.test:11434"]
