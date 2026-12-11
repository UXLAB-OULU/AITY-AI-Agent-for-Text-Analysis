import { describe, expect, it } from 'vitest'

import { methodLabel, noEstimateText, verdictText } from './sustainability'

const base = { energy_difference_kwh: 0.0006, co2e_difference_kg: 0.00002, no_estimate_inputs: [] }

describe('sustainability texts', () => {
  it('labels the methodology', () => {
    expect(methodLabel('ecologits')).toBe('Estimated · EcoLogits')
    expect(methodLabel('aity_cpu_model')).toBe('Estimated · CPU time')
    expect(methodLabel(null)).toBe('No estimate')
  })

  it('states the comparison verdict', () => {
    expect(verdictText({ ...base, more_energy: 'A', more_co2e: 'A' })).toBe(
      'A used more energy (+0.6 Wh) and emitted more CO₂e (+0.02 g)',
    )
    expect(verdictText({ ...base, more_energy: 'A', more_co2e: 'B' })).toBe(
      'A used more energy (+0.6 Wh); B emitted more CO₂e (+0.02 g)',
    )
    expect(verdictText({ ...base, more_energy: 'equal', more_co2e: 'equal' })).toBe(
      'Both used the same energy, with the same CO₂e',
    )
  })

  it('names inputs without an estimate', () => {
    expect(noEstimateText([])).toBeNull()
    expect(noEstimateText(['B'])).toBe('Input B has no estimate and counts as 0.')
    expect(noEstimateText(['A', 'B'])).toBe('Inputs A, B have no estimate and count as 0.')
  })
})
