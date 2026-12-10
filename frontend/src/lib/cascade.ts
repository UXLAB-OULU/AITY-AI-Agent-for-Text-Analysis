// What a delete takes with it (ADR-010: comparisons and syntheses go with their input analyses).
import type { AnalysisResultOut, ComparisonOut, SynthesisOut } from '@/api/types'

export interface Dependant {
  kind: 'analysis' | 'comparison' | 'synthesis'
  id: string
}

function usesAny(inputs: { analysis_id: string }[], ids: ReadonlySet<string>): boolean {
  return inputs.some((input) => ids.has(input.analysis_id))
}

/** Comparisons and syntheses built on any of the given analyses. */
export function resultsBuiltOn(
  analysisIds: Iterable<string>,
  comparisons: readonly ComparisonOut[],
  syntheses: readonly SynthesisOut[],
): Dependant[] {
  const ids = new Set(analysisIds)
  return [
    ...comparisons
      .filter((c) => usesAny(c.inputs, ids))
      .map((c) => ({ kind: 'comparison' as const, id: c.comparison_id })),
    ...syntheses
      .filter((s) => usesAny(s.inputs, ids))
      .map((s) => ({ kind: 'synthesis' as const, id: s.synthesis_id })),
  ]
}

/** Everything deleted with a document: its analyses, then the results built on them. */
export function dependantsOfDocument(
  documentId: string,
  analyses: readonly AnalysisResultOut[],
  comparisons: readonly ComparisonOut[],
  syntheses: readonly SynthesisOut[],
): Dependant[] {
  const own = analyses.filter((a) => a.document_id === documentId).map((a) => a.analysis_id)
  return [
    ...own.map((id) => ({ kind: 'analysis' as const, id })),
    ...resultsBuiltOn(own, comparisons, syntheses),
  ]
}
