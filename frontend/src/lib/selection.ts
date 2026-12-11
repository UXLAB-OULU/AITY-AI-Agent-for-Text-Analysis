// Rules for the Compare / Synthesise top bar from the ticked analyses (W7 decision 8).
import type { AnalysisResultOut } from '@/api/types'

export const SYNTHESIS_MIN = 2
export const SYNTHESIS_MAX = 5

export const HINT_SELECT = 'Select 2 to compare, 2–5 to synthesise'
export const TIP_ONE_PER_DOCUMENT = 'Pick at most one analysis per document'
export const TIP_COMPARE_TWO = 'Compare takes exactly 2 analyses'
export const TIP_SYNTHESIS_RANGE = 'Synthesise takes 2–5 analyses'

export interface SelectionState {
  count: number
  canCompare: boolean
  canSynthesise: boolean
  /** Both ticked analyses come from one document (the comparison compares the models). */
  sameDocument: boolean
  /** Tooltip on an inactive Compare button, null when active. */
  compareTip: string | null
  /** Tooltip on an inactive Synthesise button, null when active. */
  synthesiseTip: string | null
  /** Text next to the buttons: the hint when nothing applies, else the count. */
  status: string
}

/** Work out what the ticked analyses allow; only `ok` analyses can be ticked at all. */
export function selectionState(ticked: readonly AnalysisResultOut[]): SelectionState {
  const count = ticked.length
  const documents = new Set(ticked.map((a) => a.document_id))
  const oneDocumentEach = documents.size === count
  const sameDocument = count === 2 && documents.size === 1
  const canCompare = count === 2
  const canSynthesise = count >= SYNTHESIS_MIN && count <= SYNTHESIS_MAX && oneDocumentEach

  let synthesiseTip: string | null = null
  if (!canSynthesise) {
    synthesiseTip =
      count >= SYNTHESIS_MIN && count <= SYNTHESIS_MAX && !oneDocumentEach
        ? TIP_ONE_PER_DOCUMENT
        : TIP_SYNTHESIS_RANGE
  }

  let status: string
  if (!canCompare && !canSynthesise) {
    status = count === 0 ? HINT_SELECT : `${count} selected · ${HINT_SELECT}`
  } else {
    status = `${count} selected${sameDocument ? ', same document' : ''}`
  }

  return {
    count,
    canCompare,
    canSynthesise,
    sameDocument,
    compareTip: canCompare ? null : TIP_COMPARE_TWO,
    synthesiseTip,
    status,
  }
}
