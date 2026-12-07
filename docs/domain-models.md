# Domain models

The domain models are plain, immutable data shapes shared by services, repositories and the API.

- **User**: an account. The password hash stays inside the service layer.
- **Session**: a named workspace that groups one user's documents. It holds no model choice; provider and model are picked per analysis.
- **Document**: an uploaded file kept as text only. See [document upload](document-upload.md).
- **AnalysisResult**: the stored record of one analysis. See [analysis results](analysis-results.md).
- **ComparisonResult**: the stored record of one comparison of two analyses: their ids, the LLM payload (a summary plus shared and one-sided keywords and topics) and a computed sustainability verdict.
- **SynthesisResult**: the stored record of one synthesis of 2-5 analyses: their ids in label order, the LLM payload (one combined text plus shared keywords and topics) and the summed sustainability figures.
- **SustainabilityMetrics**: the energy and CO2e estimate stored with each analysis. See [sustainability estimation](sustainability-estimation.md). Comparisons and syntheses store figures computed from their inputs instead (which input used more, or the sum); the comparison or synthesis call itself is not measured.
- **UserApiKey**: one encrypted cloud-provider key per user. See [API keys](api-keys.md).

Shared conventions:

- All timestamps are timezone-aware and stored in UTC; naive datetimes are rejected.
- Models validate themselves, so an inconsistent record cannot be created. Analyses, comparisons and syntheses follow the same status rules (see [analysis results](analysis-results.md)).
- API request and response shapes are separate from these models. See [API models](api-models.md).
