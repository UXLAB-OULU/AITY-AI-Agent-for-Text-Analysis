// The open session: its documents, results and running jobs, and every action on them.
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import type { ApiError } from '@/api/client'
import {
  analysesApi,
  comparisonsApi,
  documentsApi,
  jobsApi,
  sessionsApi,
  synthesesApi,
} from '@/api/endpoints'
import type {
  AnalysisResultOut,
  ComparisonOut,
  DocumentOut,
  JobKind,
  JobOut,
  ProviderName,
  SessionOut,
  SessionUpdate,
  SynthesisOut,
} from '@/api/types'
import { useJobPolling } from '@/composables/useJobPolling'
import { uploadProblem } from '@/lib/constants'
import { errorText } from '@/lib/messages'
import { notify } from '@/lib/notify'

export interface UploadItem {
  key: number
  name: string
  progress: number
  error: string | null
}

/** A job that ended in 404/410; shown as a message with "Run again". */
export interface LostJob {
  job: JobOut
  code: string
}

function newestFirst<T extends { created_at: string }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => b.created_at.localeCompare(a.created_at))
}

function upsertBy<T>(rows: T[], row: T, id: (r: T) => string): T[] {
  const key = id(row)
  return rows.some((r) => id(r) === key)
    ? rows.map((r) => (id(r) === key ? row : r))
    : [row, ...rows]
}

export const useWorkspaceStore = defineStore('workspace', () => {
  const sessionId = ref<string | null>(null)
  const session = ref<SessionOut | null>(null)
  const documents = ref<DocumentOut[]>([])
  const analyses = ref<AnalysisResultOut[]>([])
  const comparisons = ref<ComparisonOut[]>([])
  const syntheses = ref<SynthesisOut[]>([])
  const uploads = ref<UploadItem[]>([])
  const lostJobs = ref<LostJob[]>([])
  const loading = ref(false)
  const loadError = ref<ApiError | null>(null)
  let uploadKey = 0

  const polling = useJobPolling({
    onFinished: async (job) => {
      if (job.session_id !== sessionId.value || !job.result_id) return
      await reloadResult(job.kind, job.result_id)
    },
    onFailed: async (job) => {
      if (job.session_id !== sessionId.value) return
      notify({ severity: 'error', summary: 'Job failed', detail: job.error?.message })
      await reloadResults()
    },
    onLost: async (job, error) => {
      if (job.session_id !== sessionId.value) return
      await reloadResults()
      lostJobs.value = [...lostJobs.value, { job, code: error.code }]
    },
  })

  /** Queued and running jobs of this session, oldest first. */
  const jobs = computed(() => polling.jobs.value)

  const documentsById = computed(() => new Map(documents.value.map((d) => [d.id, d])))
  const analysesById = computed(() => new Map(analyses.value.map((a) => [a.analysis_id, a])))

  function analysesOf(documentId: string): AnalysisResultOut[] {
    return analyses.value.filter((a) => a.document_id === documentId)
  }

  function analysisJobsOf(documentId: string): JobOut[] {
    return jobs.value.filter((j) => j.kind === 'analysis' && j.input_ids[0] === documentId)
  }

  /** Open a session: read everything, start polling its active jobs. */
  async function load(sid: string): Promise<void> {
    if (sessionId.value !== sid) reset()
    sessionId.value = sid
    loading.value = true
    loadError.value = null
    try {
      const [s, docs, active] = await Promise.all([
        sessionsApi.get(sid),
        documentsApi.list(sid),
        jobsApi.listForSession(sid),
        reloadResults(),
      ])
      if (sessionId.value !== sid) return
      session.value = s
      documents.value = docs
      for (const job of [...active].reverse()) {
        if (job.status === 'queued' || job.status === 'running') polling.track(job)
      }
    } catch (error) {
      loadError.value = error as ApiError
    } finally {
      loading.value = false
    }
  }

  /** Re-read the three result lists (after a lost job, a failed job or a cascade delete). */
  async function reloadResults(): Promise<void> {
    const sid = sessionId.value
    if (!sid) return
    const [a, c, y] = await Promise.all([
      analysesApi.list(sid),
      comparisonsApi.list(sid),
      synthesesApi.list(sid),
    ])
    if (sessionId.value !== sid) return
    analyses.value = a
    comparisons.value = c
    syntheses.value = y
  }

  async function reloadResult(kind: JobKind, id: string): Promise<void> {
    if (kind === 'analysis') {
      const row = await analysesApi.get(id)
      analyses.value = newestFirst(upsertBy(analyses.value, row, (r) => r.analysis_id))
    } else if (kind === 'comparison') {
      const row = await comparisonsApi.get(id)
      comparisons.value = newestFirst(upsertBy(comparisons.value, row, (r) => r.comparison_id))
    } else {
      const row = await synthesesApi.get(id)
      syntheses.value = newestFirst(upsertBy(syntheses.value, row, (r) => r.synthesis_id))
    }
  }

  /** Leave the session: stop polling, forget its data (ticks live in the page, decision 9). */
  function reset(): void {
    polling.stop()
    sessionId.value = null
    session.value = null
    documents.value = []
    analyses.value = []
    comparisons.value = []
    syntheses.value = []
    uploads.value = []
    lostJobs.value = []
    loadError.value = null
  }

  async function updateSession(body: SessionUpdate): Promise<void> {
    if (!sessionId.value) return
    session.value = await sessionsApi.update(sessionId.value, body)
  }

  /** Upload files one after another; a failed file stays listed with its error. */
  async function uploadFiles(files: File[]): Promise<void> {
    const sid = sessionId.value
    if (!sid) return
    for (const file of files) {
      const item: UploadItem = { key: ++uploadKey, name: file.name, progress: 0, error: null }
      uploads.value = [...uploads.value, item]
      const patch = (change: Partial<UploadItem>) => {
        uploads.value = uploads.value.map((u) => (u.key === item.key ? { ...u, ...change } : u))
      }
      const problem = uploadProblem(file)
      if (problem) {
        patch({ error: problem })
        continue
      }
      try {
        const doc = await documentsApi.upload(sid, file, (progress) => patch({ progress }))
        if (sessionId.value !== sid) return
        documents.value = [...documents.value, doc]
        uploads.value = uploads.value.filter((u) => u.key !== item.key)
        if (session.value)
          session.value = { ...session.value, document_count: documents.value.length }
      } catch (error) {
        patch({ error: errorText(error) })
      }
    }
  }

  function dismissUpload(key: number): void {
    uploads.value = uploads.value.filter((u) => u.key !== key)
  }

  async function deleteDocument(documentId: string): Promise<void> {
    await documentsApi.remove(documentId)
    documents.value = documents.value.filter((d) => d.id !== documentId)
    if (session.value) session.value = { ...session.value, document_count: documents.value.length }
    await reloadResults()
  }

  async function analyse(
    documentId: string,
    provider: ProviderName,
    model: string,
  ): Promise<JobOut> {
    const job = await analysesApi.submit(sessionId.value!, documentId, provider, model)
    polling.track(job)
    return job
  }

  async function compare(ids: string[], provider: ProviderName, model: string): Promise<JobOut> {
    const job = await comparisonsApi.submit(sessionId.value!, ids, provider, model)
    polling.track(job)
    return job
  }

  async function synthesise(ids: string[], provider: ProviderName, model: string): Promise<JobOut> {
    const job = await synthesesApi.submit(sessionId.value!, ids, provider, model)
    polling.track(job)
    return job
  }

  /** Re-run a failed result in place (ADR-006 §4.10). */
  async function retry(kind: JobKind, id: string): Promise<JobOut> {
    const api = { analysis: analysesApi, comparison: comparisonsApi, synthesis: synthesesApi }[kind]
    const job = await api.retry(id)
    polling.track(job)
    return job
  }

  /** Submit a lost job again with the same inputs and model. */
  async function rerun(lost: LostJob): Promise<void> {
    const { job } = lost
    dismissLost(job.id)
    if (job.retry_of) await retry(job.kind, job.retry_of)
    else if (job.kind === 'analysis') await analyse(job.input_ids[0]!, job.provider, job.model)
    else if (job.kind === 'comparison') await compare(job.input_ids, job.provider, job.model)
    else await synthesise(job.input_ids, job.provider, job.model)
  }

  function dismissLost(jobId: string): void {
    lostJobs.value = lostJobs.value.filter((l) => l.job.id !== jobId)
  }

  /** Cancel a queued job (a running one answers 409 job_running). */
  async function cancelJob(jobId: string): Promise<void> {
    await jobsApi.cancel(jobId)
    polling.untrack(jobId)
  }

  async function deleteAnalysis(id: string): Promise<void> {
    await analysesApi.remove(id)
    analyses.value = analyses.value.filter((a) => a.analysis_id !== id)
    await reloadResults()
  }

  async function deleteComparison(id: string): Promise<void> {
    await comparisonsApi.remove(id)
    comparisons.value = comparisons.value.filter((c) => c.comparison_id !== id)
  }

  async function deleteSynthesis(id: string): Promise<void> {
    await synthesesApi.remove(id)
    syntheses.value = syntheses.value.filter((s) => s.synthesis_id !== id)
  }

  return {
    sessionId,
    session,
    documents,
    analyses,
    comparisons,
    syntheses,
    uploads,
    lostJobs,
    jobs,
    loading,
    loadError,
    documentsById,
    analysesById,
    analysesOf,
    analysisJobsOf,
    load,
    reloadResults,
    reset,
    updateSession,
    uploadFiles,
    dismissUpload,
    deleteDocument,
    analyse,
    compare,
    synthesise,
    retry,
    rerun,
    dismissLost,
    cancelJob,
    deleteAnalysis,
    deleteComparison,
    deleteSynthesis,
  }
})
