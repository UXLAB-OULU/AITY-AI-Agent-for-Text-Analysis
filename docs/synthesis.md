# Syntheses

A synthesis asks a model for one combined text over 2-5 analysis results of one session, one per document, and the keywords and topics they share. Decided in ADR-010.

## Inputs

- Two to five distinct analyses, all the user's and in the session of the request. The order gives the labels 1 to n.
- All must have status `ok` (`422 input_not_ok` otherwise, naming the inputs by label).
- At most one analysis per document (`422 duplicate_document_input`); to compare two readings of one document, use a [comparison](comparison.md).

## What the model sees

Each input's summary, keywords and topics, labelled 1 to n with the provider and model that made it. Document names, ids, dates and energy figures are never sent. The inputs are read when the job starts. The prompt variant is `default_synthesis`, chosen by the operator.

## What comes back

- `synthesis`: one combined text on what the documents have in common, how they relate and where they differ (asked to stay under 250 words; not checked).
- `shared_keywords` and `shared_topics`: items at least two inputs cover. Empty lists are fine: the inputs may share nothing.

Normalising works as for comparisons. The result is `partial` when the text is empty or a list holds more than 10 keywords or 6 topics.

## Sustainability

The synthesis call is not measured. The row stores the summed energy and CO2e of its input analyses, the inputs without an estimate (counted as 0) and the estimation sources present.

## Lifetime

A synthesis keeps no copy of its inputs and is deleted with any of them, with their documents and with its session. The database removes a comparison on its own; for a synthesis the repositories remove it first when an input analysis or document is deleted (see [repository contract](repository-contract.md)).

## Routes

| Route | Answer |
|---|---|
| `POST /sessions/{sid}/syntheses` with `analysis_ids` (2-5), `provider`, `model` | `202` job |
| `GET /sessions/{sid}/syntheses` | the session's syntheses, newest first |
| `GET /syntheses/{id}` | the synthesis with its inputs |
| `POST /syntheses/{id}/retry` | `202` job |
| `DELETE /syntheses/{id}` | `204`; `409` while its retry waits or runs |

Related notes: [comparison](comparison.md), [jobs](jobs.md), [retry](retry.md), [API models](api-models.md).
