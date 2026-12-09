# Input limits and truncation

A document longer than a model can take is not refused: the analysis sends its beginning and the result says how much was left out. Decided in ADR-007.

## The limits

Every model has up to two limits, and the smaller one applies:

- **Word cap** (`max_input_words` in the [model catalogue](model-catalog.md)): set only for AITY Built-in, 5,000 words. It exists because of waiting time: a 5,000-word paper already takes 8-9 minutes on the CPU server.
- **Token budget**: the model's context window minus its output cap, minus the prompt around the document and a small reserve for the chat template. Tokens are estimated at 2.5 characters each, a cautious figure (English text measured about 3.6). A model without a context window in the catalogue has no token budget.

For English text on AITY Built-in the word cap is reached first. Cloud models have context windows of 400,000 tokens or more, so only very large uploads reach their budget.

The references section is already gone at upload (see [document upload](document-upload.md)), so it never counts against the limits.

## Where the text is cut

Only the beginning is kept. The cut falls, in this order of preference, at:

1. the last paragraph break before the limit,
2. else the last sentence end (`.`, `!` or `?`, optionally followed by a closing quote or bracket),
3. else the last whole word.

A paragraph break or sentence end is only used if it keeps at least 80% of the limit; otherwise the next rule applies. In PDF text, blank lines are page breaks, so a cut can drop up to about a page below the limit.

The model is not told that the text was cut.

## What the result records

- `used_words`: the words actually sent, on every analysis row since W6 (failed ones included). Rows from before W6 have none.
- `truncated` and `truncation_warning`, for example: "Only the first 5,000 of 7,240 words were analysed; the last 2,240 words were left out (input limit of AITY Built-in)." AITY Built-in is named by its provider name, cloud models by their model name.

A truncated result keeps its normal status (`ok` or `partial`).

## Same cut every time

The cut depends only on the stored text, the model's limits and the prompt variant. A [retry](retry.md) therefore repeats it exactly: the extra retry sentence is covered by the margins, not counted.

## Before submitting

`GET /api/v1/providers` shows each model's `max_input_words` and `max_input_chars` (the token budget in characters for the analysis prompt). A document carries its `word_count` and `char_count`, so the interface can warn before the user starts an analysis that will be cut.

## Not truncated

Comparisons and syntheses send analysis payloads, not documents, and are never cut. Analysing long documents in pieces (map-reduce) is future work.

Related: [analysis flow](analysis-flow.md), [analysis results](analysis-results.md), [model catalogue](model-catalog.md).
