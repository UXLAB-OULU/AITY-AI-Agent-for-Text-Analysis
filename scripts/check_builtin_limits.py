#!/usr/bin/env python3
"""Measure AITY Built-in (Ollama) on a real document: tokens, timings, payload validity."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from aity_web.llm.prompts import render_prompt  # noqa: E402
from aity_web.models.analysis_payload import (  # noqa: E402
    LLMAnalysisPayload,
    llm_analysis_payload_schema,
    normalize_payload,
    payload_issues,
)
from aity_web.services.text_extraction import DocumentRejectedError, extract  # noqa: E402

NUM_CTX = 16384
NUM_PREDICT = 2048
NUM_THREAD = 5
PROMPT_TOKEN_BUDGET = NUM_CTX - NUM_PREDICT  # prompt tokens left once the output cap is reserved
NS = 1e9


def load_text(path: Path) -> str:
    """Convert a PDF, DOCX or TXT file to the cleaned text an upload would store (references kept)."""
    return extract(path.name, path.read_bytes()).cleaned


def build_request(model: str, text: str) -> tuple[dict[str, Any], int]:
    """Build the /api/chat body like the product does; also return the prompt chars without the document."""
    prompt = render_prompt("default_analysis", text, action="analysis", profile="small")
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": llm_analysis_payload_schema(),
        "messages": [
            {"role": "system", "content": prompt.system_prompt},
            *({"role": m["role"], "content": m["content"]} for m in prompt.messages),
        ],
        "options": {"num_ctx": NUM_CTX, "num_predict": NUM_PREDICT, "num_thread": NUM_THREAD},
    }
    one = render_prompt("default_analysis", "x", action="analysis", profile="small")  # empty text is refused
    overhead_chars = len(one.system_prompt) + sum(len(m["content"]) for m in one.messages) - 1
    return body, overhead_chars


def evict_prefix_cache(client: httpx.Client, model: str) -> None:
    """Send a tiny unrelated prompt so the next run cannot reuse the document's cached prefix."""
    client.post(
        "/api/chat",
        json={
            "model": model,
            "stream": False,
            "think": False,
            "messages": [{"role": "user", "content": "Reply with one word."}],
            "options": {"num_ctx": NUM_CTX, "num_predict": 1, "num_thread": NUM_THREAD},
        },
    ).raise_for_status()


def check_payload(content: str) -> dict[str, Any]:
    """Parse and validate the model output; parsed / schema_valid / issues are reported separately."""
    out: dict[str, Any] = {"parsed": False, "schema_valid": False, "payload_issues": None}
    try:
        data = json.loads(content)
    except ValueError:
        return out
    out["parsed"] = True
    try:
        payload = normalize_payload(LLMAnalysisPayload.model_validate(data))
    except ValueError:
        return out
    out["schema_valid"] = True
    out["payload_issues"] = payload_issues(payload)
    return out


def run_once(client: httpx.Client, model: str, text: str, label: str, run: int, out_dir: Path) -> dict[str, Any]:
    """Call Ollama once and return the measurement row (raw response saved next to the jsonl)."""
    body, overhead_chars = build_request(model, text)
    started = time.perf_counter()
    try:
        resp = client.post("/api/chat", json=body)
        resp.raise_for_status()
    except httpx.TimeoutException:
        error = "timeout"
    except httpx.HTTPStatusError as exc:
        error = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
    except httpx.HTTPError as exc:
        error = type(exc).__name__
    else:
        error = None
    wall = time.perf_counter() - started
    if error is not None:
        return {
            "ts": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
            "document": label,
            "run": run,
            "model": model,
            "words": len(text.split()),
            "characters": len(text),
            "overhead_chars": overhead_chars,
            "wall_s": round(wall, 1),
            "error": error,
        }
    data = resp.json()

    content = data.get("message", {}).get("content", "")
    words, chars = len(text.split()), len(text)
    prompt_tokens, output_tokens = data.get("prompt_eval_count"), data.get("eval_count")
    prompt_chars = chars + overhead_chars
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (out_dir / f"{stamp}_{label}_run{run}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "ts": stamp,
        "document": label,
        "run": run,
        "model": model,
        "words": words,
        "characters": chars,
        "overhead_chars": overhead_chars,
        "prompt_eval_count": prompt_tokens,
        "eval_count": output_tokens,
        "chars_per_token": round(prompt_chars / prompt_tokens, 2) if prompt_tokens else None,
        "output_chars_per_token": round(len(content) / output_tokens, 2) if output_tokens else None,
        "load_s": round(data.get("load_duration", 0) / NS, 1),
        "prompt_eval_s": round(data.get("prompt_eval_duration", 0) / NS, 1),
        "eval_s": round(data.get("eval_duration", 0) / NS, 1),
        "wall_s": round(wall, 1),
        "done_reason": data.get("done_reason"),
        "error": None,
        **check_payload(content),
    }


def project_full_budget(rows: list[dict[str, Any]]) -> dict[str, float] | None:
    """Project the time of a full prompt budget plus the full output cap from the measured speeds."""
    measured = [
        r for r in rows
        if r.get("prompt_eval_count") and r.get("prompt_eval_s") and r.get("eval_count") and r.get("eval_s")
    ]
    if not measured:
        return None
    prompt_tps = sum(r["prompt_eval_count"] for r in measured) / sum(r["prompt_eval_s"] for r in measured)
    output_tps = sum(r["eval_count"] for r in measured) / sum(r["eval_s"] for r in measured)
    load_s = max(r["load_s"] for r in measured)
    return {
        "prompt_tokens_per_s": round(prompt_tps, 1),
        "output_tokens_per_s": round(output_tps, 2),
        "max_load_s": round(load_s, 1),
        "full_budget_s": round(PROMPT_TOKEN_BUDGET / prompt_tps + NUM_PREDICT / output_tps + load_s),
    }


def main() -> int:
    """Run each document --runs times (documents interleaved) and append the rows to runs.jsonl."""
    ap = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "exit codes: 0 all runs answered, 1 at least one run failed (timeout or Ollama error, "
            "recorded with an error field), 2 a document could not be read"
        ),
    )
    ap.add_argument("documents", nargs="+", type=Path, help="PDF, DOCX or TXT files, converted like an upload")
    ap.add_argument("--ollama-url", default="http://localhost:11434")
    ap.add_argument("--model", default="qwen3.5:4b")
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=1200.0, help="read timeout in seconds")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "var" / "acceptance")
    args = ap.parse_args()

    texts: dict[str, str] = {}
    for path in args.documents:
        try:
            texts[path.name] = load_text(path)
        except (OSError, DocumentRejectedError) as exc:
            print(f"cannot read {path}: {exc}", file=sys.stderr)
            return 2
    args.out.mkdir(parents=True, exist_ok=True)
    timeout = httpx.Timeout(args.timeout, connect=5.0)

    rows: list[dict[str, Any]] = []
    with httpx.Client(base_url=args.ollama_url.rstrip("/"), timeout=timeout) as client:
        for run in range(1, args.runs + 1):
            for label, text in texts.items():
                if not (run == 1 and label == next(iter(texts))):
                    try:
                        evict_prefix_cache(client, args.model)  # no prefix reuse between runs
                    except httpx.HTTPError as exc:
                        print(f"(cache-clearing call failed: {type(exc).__name__})", file=sys.stderr)
                row = run_once(client, args.model, text, label, run, args.out)
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                with (args.out / "runs.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    projection = project_full_budget(rows)
    if projection:
        print(
            f"prompt {projection['prompt_tokens_per_s']} tok/s, output {projection['output_tokens_per_s']} tok/s, "
            f"max load {projection['max_load_s']} s -> full budget ({PROMPT_TOKEN_BUDGET} prompt + "
            f"{NUM_PREDICT} output tokens) about {projection['full_budget_s']} s (prompt speed drops "
            "as context grows: add a margin)"
        )
    return 0 if all(r["error"] is None for r in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
