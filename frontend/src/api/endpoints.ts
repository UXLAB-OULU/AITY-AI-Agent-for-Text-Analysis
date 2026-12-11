// One function per API route the frontend uses; stores and composables call these.
import { apiUrl, request, uploadFile } from './client'
import type {
  AnalysisResultOut,
  ApiKeyCheckOut,
  ApiKeyOut,
  CloudProviderName,
  ComparisonOut,
  DocumentOut,
  HealthOut,
  JobOut,
  ProviderName,
  ProviderOut,
  SessionCreate,
  SessionOut,
  SessionUpdate,
  SynthesisOut,
  UserOut,
} from './types'

/** Largest page the list routes accept (`limit` ≤ 100). */
export const PAGE_SIZE = 100

export const healthApi = {
  get: () => request<HealthOut>('GET', '/health'),
}

export const authApi = {
  me: () => request<UserOut>('GET', '/auth/me', { allow401: true }),
  login: (username: string, password: string) =>
    request<UserOut>('POST', '/auth/login', { body: { username, password }, allow401: true }),
  register: (username: string, password: string, inviteCode: string) =>
    request<UserOut>('POST', '/auth/register', {
      body: { username, password, invite_code: inviteCode || null },
    }),
  logout: () => request<void>('POST', '/auth/logout', { allow401: true }),
}

export const sessionsApi = {
  list: (offset = 0) =>
    request<SessionOut[]>('GET', '/sessions', { query: { limit: PAGE_SIZE, offset } }),
  get: (sid: string) => request<SessionOut>('GET', `/sessions/${sid}`),
  create: (body: SessionCreate) => request<SessionOut>('POST', '/sessions', { body }),
  update: (sid: string, body: SessionUpdate) =>
    request<SessionOut>('PATCH', `/sessions/${sid}`, { body }),
  remove: (sid: string) => request<void>('DELETE', `/sessions/${sid}`),
  /** Same-origin download link for the CSV zip (the browser sends the cookie). */
  exportUrl: (sid: string) => apiUrl(`/sessions/${sid}/export`, { format: 'csv' }),
}

export const documentsApi = {
  list: (sid: string) => request<DocumentOut[]>('GET', `/sessions/${sid}/documents`),
  upload: (sid: string, file: File, onProgress?: (fraction: number) => void) =>
    uploadFile<DocumentOut>(`/sessions/${sid}/documents`, file, onProgress),
  remove: (did: string) => request<void>('DELETE', `/documents/${did}`),
}

export const analysesApi = {
  list: (sid: string) => request<AnalysisResultOut[]>('GET', `/sessions/${sid}/analyses`),
  get: (aid: string) => request<AnalysisResultOut>('GET', `/analyses/${aid}`),
  submit: (sid: string, documentId: string, provider: ProviderName, model: string) =>
    request<JobOut>('POST', `/sessions/${sid}/analyses`, {
      body: { document_id: documentId, provider, model },
    }),
  retry: (aid: string) => request<JobOut>('POST', `/analyses/${aid}/retry`),
  remove: (aid: string) => request<void>('DELETE', `/analyses/${aid}`),
}

export const comparisonsApi = {
  list: (sid: string) => request<ComparisonOut[]>('GET', `/sessions/${sid}/comparisons`),
  get: (cid: string) => request<ComparisonOut>('GET', `/comparisons/${cid}`),
  submit: (sid: string, analysisIds: string[], provider: ProviderName, model: string) =>
    request<JobOut>('POST', `/sessions/${sid}/comparisons`, {
      body: { analysis_ids: analysisIds, provider, model },
    }),
  retry: (cid: string) => request<JobOut>('POST', `/comparisons/${cid}/retry`),
  remove: (cid: string) => request<void>('DELETE', `/comparisons/${cid}`),
}

export const synthesesApi = {
  list: (sid: string) => request<SynthesisOut[]>('GET', `/sessions/${sid}/syntheses`),
  get: (yid: string) => request<SynthesisOut>('GET', `/syntheses/${yid}`),
  submit: (sid: string, analysisIds: string[], provider: ProviderName, model: string) =>
    request<JobOut>('POST', `/sessions/${sid}/syntheses`, {
      body: { analysis_ids: analysisIds, provider, model },
    }),
  retry: (yid: string) => request<JobOut>('POST', `/syntheses/${yid}/retry`),
  remove: (yid: string) => request<void>('DELETE', `/syntheses/${yid}`),
}

export const jobsApi = {
  get: (jid: string) => request<JobOut>('GET', `/jobs/${jid}`),
  cancel: (jid: string) => request<void>('DELETE', `/jobs/${jid}`),
  listForSession: (sid: string) => request<JobOut[]>('GET', `/sessions/${sid}/jobs`),
}

export const providersApi = {
  list: () => request<ProviderOut[]>('GET', '/providers'),
}

export const apiKeysApi = {
  list: () => request<ApiKeyOut[]>('GET', '/apikeys'),
  save: (provider: CloudProviderName, apiKey: string) =>
    request<ApiKeyOut>('POST', '/apikeys', { body: { provider, api_key: apiKey } }),
  remove: (provider: CloudProviderName) => request<void>('DELETE', `/apikeys/${provider}`),
  check: (provider: CloudProviderName) =>
    request<ApiKeyCheckOut>('POST', `/apikeys/${provider}/check`),
}
