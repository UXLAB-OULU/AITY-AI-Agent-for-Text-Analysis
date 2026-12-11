// Titles for documents, results and jobs, built from the open session and the model catalogue.
import type { AnalysisResultOut, ComparisonOut, JobOut, SynthesisOut } from '@/api/types'
import type { Dependant } from '@/lib/cascade'
import { formatShortDateTime, plural } from '@/lib/format'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

const MISSING_DOCUMENT = 'deleted document'

export function useLabels() {
  const ws = useWorkspaceStore()
  const providers = useProvidersStore()

  function documentName(documentId: string | null | undefined): string {
    if (!documentId) return MISSING_DOCUMENT
    return ws.documentsById.get(documentId)?.original_filename ?? MISSING_DOCUMENT
  }

  function analysisDocumentName(analysisId: string): string {
    const analysis = ws.analysesById.get(analysisId)
    return analysis ? documentName(analysis.document_id) : MISSING_DOCUMENT
  }

  /** "Analysis · abstract.txt · Gemini 3.6 Flash" */
  function analysisTitle(a: AnalysisResultOut, withModel = true): string {
    const base = `Analysis · ${documentName(a.document_id)}`
    return withModel ? `${base} · ${providers.shortLabel(a.provider, a.model)}` : base
  }

  /** "Comparison · a.pdf vs b.pdf" (names of the inputs as the API reports them). */
  function comparisonTitle(c: ComparisonOut): string {
    const [a, b] = c.inputs
    return `Comparison · ${a?.document_name ?? MISSING_DOCUMENT} vs ${b?.document_name ?? MISSING_DOCUMENT}`
  }

  /** "Synthesis · 3 documents" */
  function synthesisTitle(s: SynthesisOut): string {
    return `Synthesis · ${plural(s.inputs.length, 'document')}`
  }

  /** Title of a queued or running job, in the same words as its future result. */
  function jobTitle(job: JobOut): string {
    const model = providers.shortLabel(job.provider, job.model)
    if (job.kind === 'analysis') return `Analysis · ${documentName(job.input_ids[0])} · ${model}`
    if (job.kind === 'comparison') {
      const [a, b] = job.input_ids.map(analysisDocumentName)
      return `Comparison · ${a} vs ${b} · ${model}`
    }
    return `Synthesis · ${plural(job.input_ids.length, 'document')} · ${model}`
  }

  /** One line per item a delete takes with it, as in the delete dialog. */
  function dependantLine(d: Dependant): string {
    if (d.kind === 'analysis') {
      const a = ws.analysesById.get(d.id)
      return a ? `${analysisTitle(a)} (${formatShortDateTime(a.created_at)})` : 'Analysis'
    }
    if (d.kind === 'comparison') {
      const c = ws.comparisons.find((x) => x.comparison_id === d.id)
      return c ? `${comparisonTitle(c)} (${formatShortDateTime(c.created_at)})` : 'Comparison'
    }
    const s = ws.syntheses.find((x) => x.synthesis_id === d.id)
    return s ? `${synthesisTitle(s)} (${formatShortDateTime(s.created_at)})` : 'Synthesis'
  }

  return {
    documentName,
    analysisDocumentName,
    analysisTitle,
    comparisonTitle,
    synthesisTitle,
    jobTitle,
    dependantLine,
  }
}
