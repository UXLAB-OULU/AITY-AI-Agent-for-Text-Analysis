import { describe, expect, it } from 'vitest'

import { analysis } from '@/test/factories'

import {
  HINT_SELECT,
  selectionState,
  TIP_COMPARE_TWO,
  TIP_ONE_PER_DOCUMENT,
  TIP_SYNTHESIS_RANGE,
} from './selection'

describe('selectionState (decision 8)', () => {
  it('shows the hint with nothing or one ticked', () => {
    expect(selectionState([]).status).toBe(HINT_SELECT)
    const one = selectionState([analysis('a', 'd1')])
    expect(one.canCompare || one.canSynthesise).toBe(false)
    expect(one.status).toBe(`1 selected · ${HINT_SELECT}`)
  })

  it('allows both actions for two analyses of different documents', () => {
    const s = selectionState([analysis('a', 'd1'), analysis('b', 'd2')])
    expect(s).toMatchObject({ canCompare: true, canSynthesise: true, sameDocument: false })
    expect(s.compareTip).toBeNull()
    expect(s.status).toBe('2 selected')
  })

  it('compares but does not synthesise two analyses of one document', () => {
    const s = selectionState([analysis('a', 'd1'), analysis('b', 'd1')])
    expect(s).toMatchObject({ canCompare: true, canSynthesise: false, sameDocument: true })
    expect(s.synthesiseTip).toBe(TIP_ONE_PER_DOCUMENT)
    expect(s.status).toBe('2 selected, same document')
  })

  it('synthesises 3–5 from different documents, never compares them', () => {
    const four = ['d1', 'd2', 'd3', 'd4'].map((d, i) => analysis(`a${i}`, d))
    const s = selectionState(four)
    expect(s).toMatchObject({ canCompare: false, canSynthesise: true })
    expect(s.compareTip).toBe(TIP_COMPARE_TWO)
    expect(s.status).toBe('4 selected')
  })

  it('refuses a synthesis with a repeated document or more than five inputs', () => {
    const repeated = selectionState([analysis('a', 'd1'), analysis('b', 'd2'), analysis('c', 'd1')])
    expect(repeated.canSynthesise).toBe(false)
    expect(repeated.synthesiseTip).toBe(TIP_ONE_PER_DOCUMENT)
    const six = selectionState(['1', '2', '3', '4', '5', '6'].map((d) => analysis(d, d)))
    expect(six.canSynthesise).toBe(false)
    expect(six.synthesiseTip).toBe(TIP_SYNTHESIS_RANGE)
  })
})
