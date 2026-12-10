import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/client'
import { jobsApi } from '@/api/endpoints'
import { job } from '@/test/factories'

import { useJobPolling } from './useJobPolling'

describe('useJobPolling (ADR-006: 202 + poll)', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  function setup() {
    const handlers = { onFinished: vi.fn(), onFailed: vi.fn(), onLost: vi.fn() }
    return { handlers, polling: useJobPolling(handlers, 1000) }
  }

  it('polls until the job finishes, then hands it to onFinished', async () => {
    const get = vi
      .spyOn(jobsApi, 'get')
      .mockResolvedValueOnce(job('j1', 'running'))
      .mockResolvedValueOnce(job('j1', 'finished'))
    const { handlers, polling } = setup()
    polling.track(job('j1', 'queued'))
    expect(polling.jobs.value.map((j) => j.status)).toEqual(['queued'])

    await vi.advanceTimersByTimeAsync(1000)
    expect(polling.jobs.value.map((j) => j.status)).toEqual(['running'])
    await vi.advanceTimersByTimeAsync(1000)
    expect(get).toHaveBeenCalledTimes(2)
    expect(polling.jobs.value).toEqual([])
    expect(handlers.onFinished).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'j1', result_id: 'a-new' }),
    )
    await vi.advanceTimersByTimeAsync(5000)
    expect(get).toHaveBeenCalledTimes(2) // nothing left to poll
  })

  it('sends a job that failed without a result to onFailed', async () => {
    vi.spyOn(jobsApi, 'get').mockResolvedValue(
      job('j1', 'failed', { error: { code: 'document_gone', message: 'Deleted' } }),
    )
    const { handlers, polling } = setup()
    polling.track(job('j1', 'running'))
    await vi.advanceTimersByTimeAsync(1000)
    expect(handlers.onFailed).toHaveBeenCalledOnce()
  })

  it('sends 410 job_lost and 404 to onLost', async () => {
    vi.spyOn(jobsApi, 'get')
      .mockRejectedValueOnce(new ApiError(410, 'job_lost', 'Lost'))
      .mockRejectedValueOnce(new ApiError(404, 'job_not_found', 'Unknown'))
    const { handlers, polling } = setup()
    polling.track(job('j1', 'queued'))
    polling.track(job('j2', 'queued'))
    await vi.advanceTimersByTimeAsync(1000)
    expect(handlers.onLost).toHaveBeenCalledTimes(2)
    expect(handlers.onLost.mock.calls[0]![1].code).toBe('job_lost')
    expect(polling.jobs.value).toEqual([])
  })

  it('keeps polling through network errors', async () => {
    const get = vi
      .spyOn(jobsApi, 'get')
      .mockRejectedValueOnce(new ApiError(0, 'network_error', 'Offline'))
      .mockResolvedValueOnce(job('j1', 'finished'))
    const { handlers, polling } = setup()
    polling.track(job('j1', 'queued'))
    await vi.advanceTimersByTimeAsync(2000)
    expect(get).toHaveBeenCalledTimes(2)
    expect(handlers.onFinished).toHaveBeenCalledOnce()
  })

  it('stops when untracked or stopped', async () => {
    const get = vi.spyOn(jobsApi, 'get').mockResolvedValue(job('j1', 'queued'))
    const { polling } = setup()
    polling.track(job('j1', 'queued'))
    polling.untrack('j1')
    await vi.advanceTimersByTimeAsync(3000)
    expect(get).not.toHaveBeenCalled()
    polling.track(job('j2', 'queued'))
    polling.stop()
    await vi.advanceTimersByTimeAsync(3000)
    expect(get).not.toHaveBeenCalled()
  })
})
