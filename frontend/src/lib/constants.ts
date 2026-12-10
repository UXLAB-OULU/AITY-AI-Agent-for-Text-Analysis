// Hand-kept copies of server settings the API does not expose (W7 decisions 14, 18–20).
// Update by hand when src/aity_web/config/models.json or AITY_MAX_UPLOAD_MB changes.
import type { ProviderName } from '@/api/types'

/** Upload size limit shown next to the drop zone; the API's 413 answer stays the real guard. */
export const MAX_UPLOAD_MB = 20

/** File types the upload accepts. */
export const UPLOAD_ACCEPT = '.pdf,.docx,.txt'

/** The no-cost, server-hosted provider (ADR-009); the only one without an API key. */
export const BUILTIN_PROVIDER: ProviderName = 'ollama'

/** AITY Built-in jobs one user may have queued or running at once (429 too_many_jobs). */
export const BUILTIN_JOBS_PER_USER = 2

/** How often a queued or running job is polled. */
export const JOB_POLL_MS = 2000

/**
 * Latency hint per `provider:model`, copied from models.json `latency_hint` (decision 14).
 * The API's own `latency_hint` field is not read; a model missing here shows no hint (decision 19).
 */
export const LATENCY_HINTS: Readonly<Record<string, string>> = {
  'gemini:gemini-3.5-flash-lite': 'A few seconds',
  'gemini:gemini-3.6-flash': 'A few seconds',
  'openai:gpt-5.4-mini-2026-03-17': 'A few seconds',
  'openai:gpt-5.4-nano-2026-03-17': 'A few seconds',
  'anthropic:claude-haiku-5-5': 'A few seconds',
  'anthropic:claude-sonnet-5-5': '5-20 seconds',
  'ollama:qwen3.5:4b':
    'About 3 minutes for a short text, 8-9 minutes for a 5,000-word paper (CPU only, one job at a time)',
}

/** The latency hint for a model, or null when the frontend map has none. */
export function latencyHint(provider: string, model: string): string | null {
  return LATENCY_HINTS[`${provider}:${model}`] ?? null
}

const UPLOAD_EXTENSIONS = ['.pdf', '.docx', '.txt']

/** Client-side check before uploading; null when fine. The API stays the real guard (413/422). */
export function uploadProblem(file: { name: string; size: number }): string | null {
  const name = file.name.toLowerCase()
  if (!UPLOAD_EXTENSIONS.some((ext) => name.endsWith(ext))) return 'Only PDF, DOCX or TXT files.'
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `Larger than ${MAX_UPLOAD_MB} MB.`
  if (file.size === 0) return 'The file is empty.'
  return null
}
