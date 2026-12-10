// Response and request shapes of the AITY API (/api/v1), mirroring src/aity_web/models/api.py.

export type ProviderName = 'gemini' | 'openai' | 'anthropic' | 'ollama'
export type CloudProviderName = Exclude<ProviderName, 'ollama'>
export type ResultStatus = 'ok' | 'partial' | 'failed'
export type FailureKind = 'invalid_json' | 'schema_mismatch' | 'length' | 'other'
export type EstimateStatus = 'ok' | 'partial' | 'unavailable'
export type EstimationSource = 'ecologits' | 'aity_cpu_model'
export type SourceType = 'pdf' | 'docx' | 'txt'
export type JobKind = 'analysis' | 'comparison' | 'synthesis'
export type JobStatus = 'queued' | 'running' | 'finished' | 'failed'
export type Verdict = 'A' | 'B' | 'equal'

export interface ErrorBody {
  error: { code: string; message: string; job_ids?: string[] }
}

export interface UserOut {
  id: string
  username: string
  created_at: string
}

export interface SessionOut {
  id: string
  name: string
  description: string | null
  document_count: number
  created_at: string
  updated_at: string
}

export interface SessionCreate {
  name: string
  description?: string | null
}

export type SessionUpdate = Partial<SessionCreate>

export interface DocumentOut {
  id: string
  session_id: string
  original_filename: string
  source_type: SourceType
  char_count: number
  word_count: number | null
  uploaded_at: string
}

export interface ModelOut {
  id: string
  display_name: string
  tier: string
  default: boolean
  context_window: number | null
  max_input_words: number | null
  max_input_chars: number | null
  latency_hint: string
}

export interface ProviderOut {
  name: ProviderName
  display_name: string
  requires_api_key: boolean
  models: ModelOut[]
}

export interface TokenUsage {
  prompt_tokens: number | null
  output_tokens: number | null
  thought_tokens: number | null
  total_tokens: number | null
}

export interface Topic {
  label: string
  description: string
}

export interface SustainabilityOut {
  energy_kwh: number | null
  co2e_kg: number | null
  estimate_status: EstimateStatus
  estimation_source: EstimationSource | null
  latency_seconds: number
  errors: string[]
}

export interface AnalysisPayload {
  summary: string
  keywords: string[]
  topics: Topic[]
}

export interface AnalysisResultOut {
  analysis_id: string
  session_id: string
  document_id: string
  provider: ProviderName
  model: string
  prompt_variant: string
  status: ResultStatus
  error: string | null
  failure_kind: FailureKind | null
  payload: AnalysisPayload | null
  token_usage: TokenUsage | null
  sustainability: SustainabilityOut
  used_words: number | null
  truncated: boolean
  truncation_warning: string | null
  created_at: string
  finished_at: string
}

export interface ResultInputOut {
  label: string
  analysis_id: string
  missing: boolean
  document_id: string | null
  document_name: string | null
  provider: ProviderName | null
  model: string | null
  summary: string | null
  keywords: string[]
  topics: Topic[]
  energy_kwh: number | null
  co2e_kg: number | null
  estimation_source: EstimationSource | null
  no_estimate: boolean
}

export interface ComparisonPayload {
  summary: string
  shared_keywords: string[]
  keywords_only_a: string[]
  keywords_only_b: string[]
  shared_topics: string[]
  topics_only_a: string[]
  topics_only_b: string[]
}

export interface SustainabilityComparison {
  more_energy: Verdict
  more_co2e: Verdict
  energy_difference_kwh: number
  co2e_difference_kg: number
  no_estimate_inputs: string[]
}

export interface ComparisonOut {
  comparison_id: string
  session_id: string
  provider: ProviderName
  model: string
  prompt_variant: string
  status: ResultStatus
  error: string | null
  failure_kind: FailureKind | null
  payload: ComparisonPayload | null
  inputs: ResultInputOut[]
  same_document: boolean
  sustainability: SustainabilityComparison
  token_usage: TokenUsage | null
  created_at: string
  finished_at: string
}

export interface SynthesisPayload {
  synthesis: string
  shared_keywords: string[]
  shared_topics: string[]
}

export interface SustainabilitySum {
  energy_kwh: number
  co2e_kg: number
  no_estimate_inputs: string[]
  sources: EstimationSource[]
}

export interface SynthesisOut {
  synthesis_id: string
  session_id: string
  provider: ProviderName
  model: string
  prompt_variant: string
  status: ResultStatus
  error: string | null
  failure_kind: FailureKind | null
  payload: SynthesisPayload | null
  inputs: ResultInputOut[]
  sustainability: SustainabilitySum
  token_usage: TokenUsage | null
  created_at: string
  finished_at: string
}

export interface JobOut {
  id: string
  kind: JobKind
  session_id: string
  provider: ProviderName
  model: string
  input_ids: string[]
  retry_of: string | null
  status: JobStatus
  queue_position: number | null
  result_id: string | null
  result_status: ResultStatus | null
  error: { code: string; message: string } | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface ApiKeyOut {
  provider: CloudProviderName
  mask: string
  created_at: string
  updated_at: string
}

export interface ApiKeyCheckOut {
  provider: CloudProviderName
  valid: true
}

export interface HealthOut {
  status: 'ok'
}
