import { describe, expect, it } from 'vitest'

import { analysis, comparison, synthesis } from '@/test/factories'

import { dependantsOfDocument, resultsBuiltOn } from './cascade'

describe('delete cascade (ADR-010)', () => {
  const analyses = [analysis('a1', 'd1'), analysis('a2', 'd1'), analysis('b1', 'd2')]
  const comparisons = [comparison('c1', 'a1', 'b1'), comparison('c2', 'a2', 'b1')]
  const syntheses = [synthesis('y1', ['a2', 'b1'])]

  it('lists the comparisons and syntheses built on an analysis', () => {
    expect(resultsBuiltOn(['a1'], comparisons, syntheses)).toEqual([
      { kind: 'comparison', id: 'c1' },
    ])
    expect(resultsBuiltOn(['b1'], comparisons, syntheses).map((d) => d.id)).toEqual([
      'c1',
      'c2',
      'y1',
    ])
  })

  it('lists a document’s analyses first, then what is built on them', () => {
    expect(dependantsOfDocument('d1', analyses, comparisons, syntheses)).toEqual([
      { kind: 'analysis', id: 'a1' },
      { kind: 'analysis', id: 'a2' },
      { kind: 'comparison', id: 'c1' },
      { kind: 'comparison', id: 'c2' },
      { kind: 'synthesis', id: 'y1' },
    ])
    expect(dependantsOfDocument('d9', analyses, comparisons, syntheses)).toEqual([])
  })
})
