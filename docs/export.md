# Session export

A session can be downloaded as one zip file: `GET /api/v1/sessions/{id}/export?format=csv`. The workspace header has an **Export CSV** button that is a plain same-origin link, so the browser sends the login cookie and saves the file itself.

## What the zip holds

The file is named `aity-<session-name>-<YYYY-MM-DD>.zip` (the name reduced to ASCII letters, digits and dashes, the date of the export in UTC). It contains:

| File | Content |
|---|---|
| `session.txt` | the session name, description and creation time |
| `documents.csv` | one row per document: id, file name, type, word and character counts, upload time |
| `analyses.csv` | one row per analysis: document, provider and model, status, failure kind and error, summary, keywords, topics, words used and truncation, tokens, energy and CO2e with their method, latency, times |
| `comparisons.csv` | one row per comparison: the two input analyses and their documents, same-document flag, model, status, summary, shared and one-sided keywords and topics, the energy verdict |
| `syntheses.csv` | one row per synthesis: input analyses and documents, model, status, synthesis text, shared keywords and topics, summed energy and CO2e |

Rows are in the order they were created. The column lists are fixed in `services/export_service.py` and checked by the tests.

## Rules

- **CSV only in v1.** `format` accepts only `csv` (the default); any other value is a 422. JSON export is future work and will use the same URL.
- **No document text.** The export holds metadata and results, not the uploaded text.
- **Every status.** Ok, partial and failed rows are all exported; failed rows carry their error and failure kind.
- **Finished results only.** Queued and running jobs have no stored row yet, so they are left out; they do not block the export.
- **Owner only.** Another user's session answers 404, like a missing one.
- **Spreadsheet-friendly.** UTF-8 with a byte-order mark (so Excel shows ä and ö), comma-separated, RFC 4180 quoting, CRLF line ends, times in ISO 8601 UTC with a `Z`, empty cells for missing values, `true`/`false` for flags.
- **Lists in one cell.** Keywords and other lists are joined with `; `. Analysis topics are written as `label: description` items joined with ` | `.
- **Formula escaping.** LLM output and file names are untrusted. A text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`, so a spreadsheet shows it as text instead of running it as a formula.

The zip is built in memory with the standard `csv` and `zipfile` modules; a session's results are small enough for that.
