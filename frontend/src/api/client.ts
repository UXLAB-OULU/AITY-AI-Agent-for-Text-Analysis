// The one HTTP client of the app: same-origin fetch to /api/v1, one error shape, 401 handling.
// Components never call it directly; stores and composables do (docs/frontend-structure.md).

export const API_BASE = '/api/v1'

/** An API answer other than 2xx, or no answer at all (status 0, code `network_error`). */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly jobIds: string[]

  constructor(status: number, code: string, message: string, jobIds: string[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.jobIds = jobIds
  }
}

type UnauthorizedHandler = () => void
let unauthorizedHandler: UnauthorizedHandler | null = null

/** Register what happens on a 401 (the router sends the user to the login page). */
export function onUnauthorized(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

export interface RequestOptions {
  body?: unknown
  query?: Record<string, string | number | undefined>
  /** Pass a 401 back to the caller without redirecting (login, /auth/me). */
  allow401?: boolean
}

/** Build `/api/v1/<path>?<query>`. */
export function apiUrl(path: string, query?: RequestOptions['query']): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined) params.set(key, String(value))
  }
  const qs = params.toString()
  return `${API_BASE}${path}${qs ? `?${qs}` : ''}`
}

/** Turn a non-2xx status and its body into an ApiError; a 401 also calls the handler. */
export function toApiError(status: number, body: unknown, allow401 = false): ApiError {
  const detail = (body as { error?: { code?: unknown; message?: unknown; job_ids?: unknown } })
    ?.error
  const code = typeof detail?.code === 'string' ? detail.code : `http_${status}`
  const message =
    typeof detail?.message === 'string'
      ? detail.message
      : 'The server could not handle the request.'
  const jobIds = Array.isArray(detail?.job_ids) ? (detail.job_ids as string[]) : []
  if (status === 401 && !allow401) unauthorizedHandler?.()
  return new ApiError(status, code, message, jobIds)
}

function parseJson(text: string): unknown {
  try {
    return text ? JSON.parse(text) : undefined
  } catch {
    return undefined
  }
}

/** Send one JSON request; resolves with the parsed body (undefined for 204). */
export async function request<T>(
  method: string,
  path: string,
  opts: RequestOptions = {},
): Promise<T> {
  const init: RequestInit = { method, credentials: 'same-origin', headers: {} }
  if (opts.body !== undefined) {
    init.body = JSON.stringify(opts.body)
    init.headers = { 'Content-Type': 'application/json' }
  }
  let response: Response
  try {
    response = await fetch(apiUrl(path, opts.query), init)
  } catch {
    throw new ApiError(0, 'network_error', 'Could not reach the server. Check your connection.')
  }
  const body = parseJson(await response.text())
  if (!response.ok) throw toApiError(response.status, body, opts.allow401)
  return body as T
}

/** Upload one file as multipart field `file`, reporting progress (0–1); XHR because fetch has no upload progress. */
export function uploadFile<T>(
  path: string,
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', apiUrl(path))
    xhr.withCredentials = true
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) onProgress(event.loaded / event.total)
    }
    xhr.onload = () => {
      const body = parseJson(xhr.responseText)
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T)
      else reject(toApiError(xhr.status, body))
    }
    xhr.onerror = () =>
      reject(new ApiError(0, 'network_error', 'Could not reach the server. Check your connection.'))
    const form = new FormData()
    form.append('file', file)
    xhr.send(form)
  })
}
