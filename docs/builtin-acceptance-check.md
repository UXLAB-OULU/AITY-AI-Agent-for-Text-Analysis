# Built-in acceptance check

`scripts/check_builtin_limits.py` measures how AITY Built-in (Ollama, `qwen3.5:4b` on CPU) handles a real document under the W6 settings. Its numbers settle the Ollama read timeout and check the estimates behind the input limits (ADR-007, ADR-008). The results go into the ADR-007 appendix.

## What it sends

Each document is converted with the upload code (`text_extraction.extract()`), so a PDF, DOCX or TXT file becomes the same cleaned text an upload would store. The references section is **not** removed (an upload removes it), so give it a document without references, or keep in mind that the word count includes them.

The request is the one a Built-in analysis makes: the `default_analysis` prompt with the `small` profile, the payload schema enforced by grammar, thinking off, `num_ctx` 16384, output cap (`num_predict`) 2048 and `num_thread` 5. Ollama is called directly; no product code is involved. (The product's output cap was set to 1024 after the first run.)

## Run order

Runs are interleaved across documents (A, B, A, B, …). Before every run after the first, a tiny unrelated prompt is sent and not recorded. It clears Ollama's prefix cache, so a repeated document is processed in full and its timings are not too good. The first run also includes loading the model (`load_s`).

## What it records

One JSON line per run in `var/acceptance/runs.jsonl` (gitignored), and the raw Ollama reply next to it:

- words, characters, prompt overhead characters (prompt without the document)
- prompt tokens (`prompt_eval_count`), output tokens (`eval_count`), characters per token for the prompt and the output
- load, prompt and output durations, wall time, `done_reason`
- payload validity, three separate fields: `parsed` (JSON), `schema_valid` (`LLMAnalysisPayload`) and `payload_issues` (for example too many keywords), matching the product's `ok` / `partial` / `failed`
- `error`: empty for a run that got an answer; a timeout or Ollama error is recorded with its wall time and the next runs still go ahead

At the end it prints the measured prompt and output speeds and the projected time of a full input budget plus a full output.

## Running it on Pouta

Start Ollama with the production settings, then run the script on the VM from a repository checkout with a Python 3.11 venv:

```
docker run -d --name ollama --cpuset-cpus=0-4 -e OLLAMA_NUM_PARALLEL=1 \
  -e OLLAMA_KEEP_ALIVE=-1 -e OLLAMA_MAX_LOADED_MODELS=1 -p 127.0.0.1:11434:11434 \
  -v ollama:/root/.ollama ollama/ollama
docker exec ollama ollama pull qwen3.5:4b
python scripts/check_builtin_limits.py paper-en.pdf --runs 2
docker logs ollama 2>&1 | grep -i thread
```

The last line confirms the thread count Ollama actually used.

## Reading the results

- **Timeout:** the printed projection shows how long a full input budget (16384 − 2048 prompt tokens) plus a full output (2048 tokens) would take at the measured speeds. Prompt processing slows down as the context grows, so add a margin.
- **Characters per token:** checks the 2.5 estimate used for the token budget.
- **Overhead:** prompt overhead characters plus the measured ratio give the prompt cost without the document.
- **Output size:** `eval_count` against the 2048 cap.

## Limits of the check

Only English was measured; documents are expected in English, and 2.5 characters per token is kept as a margin (English measured 3.6). A ~5,000-word English document fills about two thirds of the input budget, so the worst case is projected, not measured.
