// What the workspace page shares with its panel and centre: the ticks (decision 9) and its dialogs.
import { inject, type InjectionKey, type Ref } from 'vue'

import type { DocumentOut } from '@/api/types'

export type ResultTab = 'all' | 'analyses' | 'comparisons' | 'syntheses'

export interface DeleteRequest {
  title: string
  intro: string
  dependants?: string[]
  subject: string
  action: () => Promise<void>
}

export interface WorkspaceContext {
  /** Ticked analysis ids; one ref in the page, kept while the page stays mounted. */
  ticked: Ref<string[]>
  toggleTick: (analysisId: string) => void
  clearTicks: () => void
  /** Centre tab of the results list; kept while a result is open (decision 10). */
  tab: Ref<ResultTab>
  openAnalyse: (document: DocumentOut) => void
  openCompare: () => void
  openSynthesise: () => void
  confirmDelete: (request: DeleteRequest) => void
}

export const WORKSPACE_KEY: InjectionKey<WorkspaceContext> = Symbol('workspace')

/** The context provided by WorkspacePage; only its descendants may call this. */
export function useWorkspaceContext(): WorkspaceContext {
  const context = inject(WORKSPACE_KEY)
  if (!context) throw new Error('useWorkspaceContext() outside the workspace page')
  return context
}
