# Comparisons

A comparison asks a model what two analysis results of one session share and where they differ. The two results may come from two documents, or from one document analysed by two models. Decided in ADR-010.

## Inputs

- Exactly two analyses, both the user's and in the session of the request. The first is Result A, the second Result B.
- Both must have status `ok`; a partial or failed analysis answers `422 input_not_ok`, naming the input by its label.
- Inputs may come from different providers, and from an AITY Built-in model that is no longer active. The comparison call itself must use an active model.

## What the model sees

Each input's summary, keywords and topics, labelled A and B with the provider and model that made it, plus `same_document`, which tells the prompt whether it compares two documents or two readings of one. Document names, ids, dates and energy figures are never sent. The inputs are read when the job starts, not when it is submitted; this is safe because they cannot be deleted while a job uses them (see [jobs](jobs.md)).

The prompt variant is `default_comparison`, chosen by the operator (see [prompt variants](prompt-variants.md)).

## What comes back

- `summary`: two paragraphs, first what the results share, then where they differ (asked to stay under 200 words; not checked).
- `shared_keywords`, `keywords_only_a`, `keywords_only_b` and the same three lists for topic labels.

The model may merge different wordings of a keyword; nothing checks its lists against the inputs. Keywords are lowercased, topic labels keep their first spelling, and empty or repeated items are dropped. The result is `partial` when the summary is empty, a list holds more than 10 keywords or 6 topics, or one keyword or topic sits in more than one of its three lists. Failures are classified as for analyses, and a broken output can be retried (see [retry](retry.md)).

## Sustainability

The comparison call is not measured. The row stores a verdict computed from the two input analyses: which used more energy and emitted more CO2e (`A`, `B` or `equal`) and by how much. An input without an estimate counts as 0 and is listed in `no_estimate_inputs`. See [sustainability estimation](sustainability-estimation.md).

## Lifetime

A comparison keeps no copy of its inputs. It is shown with the two input analyses read live, and it is deleted together with either of them, with their documents and with its session.

## Routes

| Route | Answer |
|---|---|
| `POST /sessions/{sid}/comparisons` with `analysis_ids` (two), `provider`, `model` | `202` job |
| `GET /sessions/{sid}/comparisons` | the session's comparisons, newest first |
| `GET /comparisons/{id}` | the comparison with its inputs and `same_document` |
| `POST /comparisons/{id}/retry` | `202` job |
| `DELETE /comparisons/{id}` | `204`; `409` while its retry waits or runs |

Related notes: [synthesis](synthesis.md), [jobs](jobs.md), [retry](retry.md), [analysis results](analysis-results.md), [API models](api-models.md).
