# Analysis flow

Analysing a stored document is a background job (see [jobs](jobs.md)). Submitting it checks the session, the document, provider and model and that a key is saved, then queues the job. When the job starts, it runs three steps. No database transaction is open during the model call, which can take minutes on AITY Built-in.

1. **Read.** Load the document, check the provider and model against the registry, read and clean the text, compute the content hash (stored, not used in v1) and fetch the user's API key if the provider needs one.
2. **Call.** Fit the text into the model's input limits (see [input limits and truncation](truncation.md)), then send it to the provider with the prompt variant chosen by the operator.
3. **Write.** Turn the outcome into a stored result (failed ones included, with their failure kind), update the session's last-changed time and commit. A [retry](retry.md) overwrites its row instead of adding one.

Principles:

- Configuration mistakes (unknown provider or model, missing key, empty text) fail before any network call.
- Problems after the call starts never raise to the caller; they become a stored result with status `failed` and a short, sanitised error. Raw model output and exception text go to the server log only.
- Sustainability estimation never fails an analysis.
- If the document is deleted while the call runs, the result is dropped and the job fails with `document_gone`.
- The same steps can also run inline, without a job (`run_analysis()`), for tests only.
- Requests never choose a prompt variant.

Comparisons and syntheses follow the same three steps over input analyses instead of a document; see [comparison](comparison.md) and [synthesis](synthesis.md).

Related notes: [jobs](jobs.md), [retry](retry.md), [analysis results](analysis-results.md), [cache key](cache-key.md), [provider adapters](llm-provider-adapters.md), [provider errors](provider-errors.md), [sustainability estimation](sustainability-estimation.md).
