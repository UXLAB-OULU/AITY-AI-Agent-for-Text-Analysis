// Poll queued and running jobs until they end (ADR-006: 202 Accepted + poll), for all three actions.
import { computed, getCurrentScope, onScopeDispose, ref } from 'vue'

import { ApiError } from '@/api/client'
import { jobsApi } from '@/api/endpoints'
import type { JobOut } from '@/api/types'
import { JOB_POLL_MS } from '@/lib/constants'

export interface JobPollingHandlers {
  /** The job ended with a stored result row (ok, partial or failed): reload that row. */
  onFinished: (job: JobOut) => void | Promise<void>
  /** The job ended without a result (job.error says why, e.g. the document was deleted). */
  onFailed: (job: JobOut) => void | Promise<void>
  /** 404 job_not_found / 410 job_lost: re-read the results before offering a re-run. */
  onLost: (job: JobOut, error: ApiError) => void | Promise<void>
}

function isActive(job: JobOut): boolean {
  return job.status === 'queued' || job.status === 'running'
}

/**
 * Track jobs and poll each one every `intervalMs` while any is queued or running.
 * Ended jobs leave the list and go to exactly one handler. Polling stops with the owning scope.
 */
export function useJobPolling(handlers: JobPollingHandlers, intervalMs = JOB_POLL_MS) {
  const jobs = ref<JobOut[]>([])
  let timer: ReturnType<typeof setTimeout> | null = null
  let stopped = false

  function upsert(job: JobOut): void {
    const index = jobs.value.findIndex((j) => j.id === job.id)
    if (index === -1) jobs.value = [...jobs.value, job]
    else jobs.value = jobs.value.map((j) => (j.id === job.id ? job : j))
  }

  function untrack(jobId: string): void {
    jobs.value = jobs.value.filter((j) => j.id !== jobId)
  }

  async function end(job: JobOut): Promise<void> {
    untrack(job.id)
    if (job.status === 'finished') await handlers.onFinished(job)
    else await handlers.onFailed(job)
  }

  async function pollOnce(): Promise<void> {
    for (const job of [...jobs.value]) {
      if (stopped) return
      try {
        const fresh = await jobsApi.get(job.id)
        if (!jobs.value.some((j) => j.id === job.id)) continue // cancelled meanwhile
        if (isActive(fresh)) upsert(fresh)
        else await end(fresh)
      } catch (error) {
        if (error instanceof ApiError && (error.status === 404 || error.status === 410)) {
          untrack(job.id)
          await handlers.onLost(job, error)
        } else if (error instanceof ApiError && error.status === 401) {
          stop()
          return
        }
        // other errors (network, 5xx): keep the job and try again on the next tick
      }
    }
  }

  function schedule(): void {
    if (stopped || timer !== null || jobs.value.length === 0) return
    timer = setTimeout(async () => {
      timer = null
      await pollOnce()
      schedule()
    }, intervalMs)
  }

  /** Start tracking a job from a 202 answer or from GET /sessions/{sid}/jobs. */
  function track(job: JobOut): void {
    stopped = false
    if (!isActive(job)) {
      void end(job)
      return
    }
    upsert(job)
    schedule()
  }

  /** Stop polling and forget every job (leaving the session, logout). */
  function stop(): void {
    stopped = true
    if (timer !== null) clearTimeout(timer)
    timer = null
    jobs.value = []
  }

  if (getCurrentScope()) onScopeDispose(stop)

  return { jobs: computed(() => jobs.value), track, untrack, stop, pollOnce }
}
