// One list item for any of the three result kinds, as the centre list shows them.
import type { AnalysisResultOut, ComparisonOut, SynthesisOut } from '@/api/types'

export type ResultItem =
  | { kind: 'analysis'; row: AnalysisResultOut; at: string }
  | { kind: 'comparison'; row: ComparisonOut; at: string }
  | { kind: 'synthesis'; row: SynthesisOut; at: string }

export function resultId(item: ResultItem): string {
  if (item.kind === 'analysis') return item.row.analysis_id
  if (item.kind === 'comparison') return item.row.comparison_id
  return item.row.synthesis_id
}

/** Route name and params that open a result in the centre (decision 10). */
export function resultRoute(item: ResultItem) {
  const sid = item.row.session_id
  if (item.kind === 'analysis')
    return { name: 'analysis', params: { sid, aid: item.row.analysis_id } }
  if (item.kind === 'comparison')
    return { name: 'comparison', params: { sid, cid: item.row.comparison_id } }
  return { name: 'synthesis', params: { sid, yid: item.row.synthesis_id } }
}

/** One figure in a result's stats panel. */
export interface Stat {
  label: string
  value: string
  /** Smaller type for long values (tokens, time). */
  small?: boolean
}
