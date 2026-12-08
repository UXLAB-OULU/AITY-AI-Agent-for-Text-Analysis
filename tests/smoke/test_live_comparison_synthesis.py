"""
Live end-to-end check of comparison and synthesis, one test per provider, through the
real app built in-process on the development database:

    HTTP routes -> job runner -> three analyses -> comparison (A, B) -> synthesis (1-3)
    -> stored rows in Postgres -> delete cascade

Makes five calls per provider (one more for each retry of a broken output).
See conftest.py for how to run it and the settings it reads.
"""

from __future__ import annotations

import asyncio
import os
import time

import httpx
import pytest
from sqlalchemy import text

from aity_web.api import create_app
from aity_web.api.runtime import build_runtime, close_runtime
from aity_web.api.settings import Settings
from aity_web.services.jobs import USER_CAPS

from .conftest import KEY_ENV, selected_providers
from .test_live_analysis import _model_for, _ollama_ready

API = "/api/v1"
RETRYABLE = ("invalid_json", "schema_mismatch", "length")
DOCUMENTS = {
    "rag.txt": "Retrieval-augmented generation (RAG) combines a large language model with a "
               "search index. We evaluate RAG on question answering over scientific papers and "
               "find that retrieval reduces hallucinated citations by 40 percent, while latency "
               "grows with index size. Dense retrievers beat BM25.",
    "finetune.txt": "We study fine-tuning small language models for scientific summarisation. "
                    "Parameter-efficient methods such as LoRA reach 95 percent of full "
                    "fine-tuning quality at 2 percent of the trainable parameters. Hallucinated "
                    "facts remain the main error; evaluation uses ROUGE and human ratings.",
    "energy.txt": "This paper measures the energy use of language model inference on CPUs and "
                  "GPUs. Smaller quantised models cut energy per request by a factor of five "
                  "with a modest quality loss on summarisation. We recommend reporting energy "
                  "and carbon estimates alongside accuracy.",
}


async def _app():
    """The real app on the development database, or a skip naming what is missing."""
    try:
        runtime = build_runtime(Settings.from_env())
    except Exception as exc:  # missing settings, secrets or upload folder
        pytest.skip(f"API settings not usable ({type(exc).__name__}: {exc})")
    try:
        async with runtime.engine.connect() as conn:
            await conn.execute(text("select version_num from alembic_version"))
    except Exception as exc:
        await close_runtime(runtime)
        pytest.skip(f"development database not reachable or not migrated ({type(exc).__name__}); "
                    "start it and run `alembic upgrade head`")
    return runtime, create_app(Settings.from_env(), runtime=runtime)


async def _wait(client: httpx.AsyncClient, response: httpx.Response) -> dict:
    """Poll the job of a 202 answer until it ends."""
    assert response.status_code == 202, response.text
    url = response.headers["location"]
    for _ in range(600):
        job = (await client.get(url)).json()
        if job["status"] in ("finished", "failed"):
            return job
        await asyncio.sleep(1)
    pytest.fail(f"job {url} did not end within 10 minutes")


async def _final(client, kind: str, job: dict) -> dict:
    """The stored row of a finished job, retried once if its output was broken."""
    assert job["status"] == "finished", f"{kind} job failed: {job['error']}"
    row = (await client.get(f"{API}/{kind}/{job['result_id']}")).json()
    if row["failure_kind"] in RETRYABLE:
        retried = await _wait(client, await client.post(f"{API}/{kind}/{job['result_id']}/retry"))
        assert retried["result_id"] == job["result_id"], "a retry must keep the row's id"
        row = (await client.get(f"{API}/{kind}/{job['result_id']}")).json()
    return row


def _lines(provider: str, model: str, label: str, row: dict, text_field: str) -> list[str]:
    """Summary lines of one comparison or synthesis for the end-of-run table."""
    payload = row["payload"] or {}
    body = payload.get(text_field) or ""
    lines = [f"{provider:9s} {model:26s} {label:10s} {row['status']:8s} "
             f"tokens={(row['token_usage'] or {}).get('total_tokens')}  "
             f"words={len(body.split())}  sustainability={row['sustainability']}"]
    lines += [f"{'':9s} {k:16s}: {v}" for k, v in payload.items() if k != text_field]
    flat = body[:200].replace("\n", " ")
    lines += [f"{'':9s} {text_field:16s}: {flat}"]
    if row["error"]:
        lines.append(f"{'':9s} ! {row['error']}")
    return lines


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", selected_providers())
async def test_comparison_and_synthesis_end_to_end(provider: str, record_lines) -> None:
    model = _model_for(provider)
    if provider in KEY_ENV:
        api_key = os.environ.get(KEY_ENV[provider])
        if not api_key:
            pytest.skip(f"{KEY_ENV[provider]} is not set (add it to .env)")
    else:
        _ollama_ready(model)
    target = {"provider": provider, "model": model}
    runtime, app = await _app()
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="https://test", timeout=60) as client:
            # --- account, key, session, documents ---
            r = await client.post(f"{API}/auth/register", json={
                "username": f"smoke{provider}{int(time.time())}", "password": "correct horse battery"})
            assert r.status_code == 201, r.text
            if provider in KEY_ENV:
                r = await client.post(f"{API}/apikeys", json={"provider": provider, "api_key": api_key})
                assert r.status_code == 200, r.text
                r = await client.post(f"{API}/apikeys/{provider}/check")
                assert r.status_code == 200, f"{provider} rejected the key: {r.text}"
            sid = (await client.post(f"{API}/sessions", json={"name": f"Live smoke {provider}"})).json()["id"]
            docs = []
            for name, body in DOCUMENTS.items():
                r = await client.post(f"{API}/sessions/{sid}/documents",
                                      files={"file": (name, body.encode(), "text/plain")})
                assert r.status_code == 201, r.text
                docs.append(r.json()["id"])

            try:
                # --- three ok analyses as inputs ---
                # batches of at most the user's job cap (AITY Built-in), else all at once
                batch = USER_CAPS.get(provider, len(docs))
                jobs = []
                for start in range(0, len(docs), batch):
                    submitted = [await client.post(f"{API}/sessions/{sid}/analyses",
                                                   json={"document_id": d, **target})
                                 for d in docs[start:start + batch]]
                    jobs += [await _wait(client, r) for r in submitted]
                rows = [await _final(client, "analyses", j) for j in jobs]
                not_ok = [(r["status"], r["failure_kind"], r["error"]) for r in rows if r["status"] != "ok"]
                if any(status == "failed" for status, _, _ in not_ok):
                    pytest.fail(f"an input analysis failed: {not_ok}")
                if not_ok:
                    pytest.skip(f"{model} gave partial analyses, which cannot be inputs: {not_ok}")
                ids = [r["analysis_id"] for r in rows]

                # --- comparison ---
                job = await _wait(client, await client.post(
                    f"{API}/sessions/{sid}/comparisons", json={"analysis_ids": ids[:2], **target}))
                cmp = await _final(client, "comparisons", job)
                record_lines(_lines(provider, model, "comparison", cmp, "summary"))
                assert cmp["status"] != "failed", f"comparison failed: {cmp['failure_kind']} {cmp['error']}"
                assert cmp["token_usage"], "no token usage reported"
                assert [i["label"] for i in cmp["inputs"]] == ["A", "B"]
                assert [i["analysis_id"] for i in cmp["inputs"]] == ids[:2]
                assert cmp["same_document"] is False
                assert cmp["sustainability"]["more_energy"] in ("A", "B", "equal")

                # --- synthesis ---
                job = await _wait(client, await client.post(
                    f"{API}/sessions/{sid}/syntheses", json={"analysis_ids": ids, **target}))
                syn = await _final(client, "syntheses", job)
                record_lines(_lines(provider, model, "synthesis", syn, "synthesis"))
                assert syn["status"] != "failed", f"synthesis failed: {syn['failure_kind']} {syn['error']}"
                assert syn["token_usage"], "no token usage reported"
                assert [i["label"] for i in syn["inputs"]] == ["1", "2", "3"]
                total = sum(i["energy_kwh"] or 0.0 for i in syn["inputs"])
                assert syn["sustainability"]["energy_kwh"] == pytest.approx(total)

                # --- deleting an input deletes what was built on it, in Postgres ---
                assert (await client.delete(f"{API}/analyses/{ids[2]}")).status_code == 204
                assert (await client.get(f"{API}/syntheses/{syn['synthesis_id']}")).status_code == 404
                assert (await client.get(f"{API}/comparisons/{cmp['comparison_id']}")).status_code == 200
            finally:
                await runtime.job_runner.shutdown(wait_s=0)
                await client.delete(f"{API}/sessions/{sid}")
    finally:
        await close_runtime(runtime)
