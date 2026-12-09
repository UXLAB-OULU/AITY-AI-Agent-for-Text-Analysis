# Analysis results

A stored analysis result has two layers:

- the **payload**: what the model generated (summary, keywords, topics);
- everything the service adds: provider and model used, prompt variant, token usage, sustainability estimate, cache key (stored, not used in v1), failure kind and audit timestamps.

## Status

| Status | Meaning | Payload | Error text |
|---|---|---|---|
| `ok` | Valid payload, no problems | present | none |
| `partial` | Valid payload with semantic shortfalls (for example too few keywords) | present | the shortfalls |
| `failed` | No usable payload | none | short, sanitised reason |

Problems that make a result `partial` never trigger a retry.

## Failure kind

Every `failed` row records why it failed, and no other row has one:

| Kind | Cause | User may retry |
|---|---|---|
| `invalid_json` | the output was not valid JSON | yes |
| `schema_mismatch` | valid JSON that does not match the schema | yes |
| `length` | the output hit the token limit | yes |
| `other` | anything else: provider error, content filter, unclassified | no, start a new request |

A [retry](retry.md) overwrites the failed row in place; earlier attempts are not kept. Comparisons and syntheses use the same status and failure-kind rules. Rows stored before failure kinds existed were marked `other`.

## Input limits

Every row since W6 records `used_words`, the words sent to the model. A document over the model's limits is cut: the row has `truncated` set and a warning saying how many words were left out, and keeps its normal status. See [input limits and truncation](truncation.md).

## Payload clean-up

Before storing, text is stripped and keywords are lowercased and deduplicated. Topics are kept as written, because merging free-text labels would be guesswork.

## What the API shows

The API hides internal fields (user id, cache key, server-side warnings). See [API models](api-models.md).
