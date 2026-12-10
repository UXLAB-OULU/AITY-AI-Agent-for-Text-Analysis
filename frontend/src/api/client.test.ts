import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, apiUrl, onUnauthorized, request } from './client'

function respond(status: number, body?: unknown) {
  // a fresh Response per call: a body can be read only once
  return vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
    status === 204
      ? new Response(null, { status })
      : new Response(body === undefined ? '' : JSON.stringify(body), { status }),
  )
}

describe('api client', () => {
  afterEach(() => onUnauthorized(null))

  it('builds /api/v1 URLs with a query', () => {
    expect(apiUrl('/sessions', { limit: 100, offset: undefined })).toBe(
      '/api/v1/sessions?limit=100',
    )
  })

  it('sends JSON and parses the answer', async () => {
    const fetchMock = respond(200, { id: 's1' })
    vi.stubGlobal('fetch', fetchMock)
    await expect(request('POST', '/sessions', { body: { name: 'x' } })).resolves.toEqual({
      id: 's1',
    })
    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/v1/sessions')
    expect(init).toMatchObject({ method: 'POST', credentials: 'same-origin', body: '{"name":"x"}' })
  })

  it('resolves 204 with undefined', async () => {
    vi.stubGlobal('fetch', respond(204))
    await expect(request('DELETE', '/sessions/s1')).resolves.toBeUndefined()
  })

  it('turns the error body into an ApiError with its code and job ids', async () => {
    vi.stubGlobal(
      'fetch',
      respond(409, { error: { code: 'has_queued_jobs', message: 'Busy', job_ids: ['j1'] } }),
    )
    const error = await request('DELETE', '/documents/d1').catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 409,
      code: 'has_queued_jobs',
      message: 'Busy',
      jobIds: ['j1'],
    })
  })

  it('redirects on 401 only when the caller does not handle it', async () => {
    const handler = vi.fn()
    onUnauthorized(handler)
    vi.stubGlobal(
      'fetch',
      respond(401, { error: { code: 'not_authenticated', message: 'Log in' } }),
    )
    await expect(request('GET', '/auth/me', { allow401: true })).rejects.toBeInstanceOf(ApiError)
    expect(handler).not.toHaveBeenCalled()
    await expect(request('GET', '/sessions')).rejects.toBeInstanceOf(ApiError)
    expect(handler).toHaveBeenCalledOnce()
  })

  it('reports an unreachable server as network_error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    await expect(request('GET', '/health')).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    })
  })
})
