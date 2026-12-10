// User-facing text for API error codes where the UI says more than the server's message.
import { ApiError } from '@/api/client'
import { BUILTIN_JOBS_PER_USER } from './constants'

export const TOO_MANY_JOBS = `AITY Built-in runs ${BUILTIN_JOBS_PER_USER} jobs per user at a time. Wait for one to finish.`
export const JOB_LOST =
  "This job was lost when the server restarted. Your results were reloaded; run it again if it's missing."
export const REFERENCES_RULE = 'References sections are removed at upload'

const OVERRIDES: Readonly<Record<string, string>> = {
  too_many_jobs: TOO_MANY_JOBS,
  job_lost: JOB_LOST,
  duplicate_job: 'The same job is already queued or running.',
  api_key_in_use:
    "A queued or running job uses this key, so it can't be deleted yet. Try again when the job has finished.",
  network_error: 'Could not reach the server. Check your connection.',
}

/** The text to show for an error: an override for known codes, else the server's message. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return OVERRIDES[error.code] ?? error.message
  return 'Something went wrong. Try again.'
}

/** The error code, or null for errors that did not come from the API client. */
export function errorCode(error: unknown): string | null {
  return error instanceof ApiError ? error.code : null
}

/** Short failure_kind explanation shown with a failed result. */
export function failureKindText(kind: string | null): string | null {
  switch (kind) {
    case 'invalid_json':
      return 'The model returned invalid JSON'
    case 'schema_mismatch':
      return "The model's answer did not match the expected fields"
    case 'length':
      return 'The answer was cut off at the output limit'
    default:
      return null
  }
}

/** Retry is offered only for broken or cut-off output (ADR-006 §4.10); `other` is not retryable. */
export function isRetryable(kind: string | null): boolean {
  return kind === 'invalid_json' || kind === 'schema_mismatch' || kind === 'length'
}
