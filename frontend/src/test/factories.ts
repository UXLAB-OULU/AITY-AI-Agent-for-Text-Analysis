// Test-only: minimal API rows for unit tests.
import type {
  AnalysisResultOut,
  ComparisonOut,
  JobOut,
  ResultInputOut,
  SynthesisOut,
} from '@/api/types'

export function analysis(
  id: string,
  documentId: string,
  status: AnalysisResultOut['status'] = 'ok',
): AnalysisResultOut {
  return {
    analysis_id: id,
    session_id: 's1',
    document_id: documentId,
    provider: 'gemini',
    model: 'gemini-3.6-flash',
    prompt_variant: 'default_analysis',
    status,
    error: null,
    failure_kind: null,
    payload: null,
    token_usage: null,
    sustainability: {
      energy_kwh: null,
      co2e_kg: null,
      estimate_status: 'unavailable',
      estimation_source: null,
      latency_seconds: 1,
      errors: [],
    },
    used_words: 10,
    truncated: false,
    truncation_warning: null,
    created_at: '2026-12-09T12:00:00Z',
    finished_at: '2026-12-09T12:00:05Z',
  }
}

function input(label: string, analysisId: string): ResultInputOut {
  return {
    label,
    analysis_id: analysisId,
    missing: false,
    document_id: null,
    document_name: null,
    provider: null,
    model: null,
    summary: null,
    keywords: [],
    topics: [],
    energy_kwh: null,
    co2e_kg: null,
    estimation_source: null,
    no_estimate: true,
  }
}

export function comparison(id: string, a: string, b: string): ComparisonOut {
  return {
    comparison_id: id,
    session_id: 's1',
    provider: 'gemini',
    model: 'gemini-3.6-flash',
    prompt_variant: 'default_comparison',
    status: 'ok',
    error: null,
    failure_kind: null,
    payload: null,
    inputs: [input('A', a), input('B', b)],
    same_document: false,
    sustainability: {
      more_energy: 'A',
      more_co2e: 'A',
      energy_difference_kwh: 0,
      co2e_difference_kg: 0,
      no_estimate_inputs: [],
    },
    token_usage: null,
    created_at: '2026-12-09T12:00:00Z',
    finished_at: '2026-12-09T12:00:05Z',
  }
}

export function synthesis(id: string, ids: string[]): SynthesisOut {
  return {
    synthesis_id: id,
    session_id: 's1',
    provider: 'gemini',
    model: 'gemini-3.6-flash',
    prompt_variant: 'default_synthesis',
    status: 'ok',
    error: null,
    failure_kind: null,
    payload: null,
    inputs: ids.map((x, i) => input(String(i + 1), x)),
    sustainability: { energy_kwh: 0, co2e_kg: 0, no_estimate_inputs: [], sources: [] },
    token_usage: null,
    created_at: '2026-12-09T12:00:00Z',
    finished_at: '2026-12-09T12:00:05Z',
  }
}

export function job(id: string, status: JobOut['status'], extra: Partial<JobOut> = {}): JobOut {
  return {
    id,
    kind: 'analysis',
    session_id: 's1',
    provider: 'ollama',
    model: 'qwen3.5:4b',
    input_ids: ['d1'],
    retry_of: null,
    status,
    queue_position: status === 'queued' ? 1 : null,
    result_id: status === 'finished' ? 'a-new' : null,
    result_status: status === 'finished' ? 'ok' : null,
    error: null,
    created_at: '2026-12-09T12:00:00Z',
    started_at: null,
    finished_at: null,
    ...extra,
  }
}
