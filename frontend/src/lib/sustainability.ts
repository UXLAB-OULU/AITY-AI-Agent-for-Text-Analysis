// Methodology chip text and tooltip per estimation source (ADR-003); every figure is an estimate.
import type { EstimationSource, SustainabilityComparison } from '@/api/types'

import { formatCo2e, formatEnergy } from './format'

export function methodLabel(source: EstimationSource | null | undefined): string {
  if (source === 'ecologits') return 'Estimated · EcoLogits'
  if (source === 'aity_cpu_model') return 'Estimated · CPU time'
  return 'No estimate'
}

export function methodTooltip(source: EstimationSource | null | undefined): string {
  if (source === 'ecologits')
    return 'Estimated by EcoLogits from the provider, the model class and the token counts. Not a measurement.'
  if (source === 'aity_cpu_model')
    return (
      'Estimated from the CPU time of the AITY Built-in container: 3.125 W per vCPU plus 0.375 W per GB ' +
      'of model memory, PUE 1.08, and 26 g CO₂e per kWh (Finnish grid average, location-based). ' +
      'CSC reports a renewable electricity supply for its data centre, so a market-based figure would be lower. ' +
      'Not a measurement.'
    )
  return 'No energy estimate could be made for this run.'
}

/** "A used more energy (+0.6 Wh) and emitted more CO₂e (+0.02 g)" from the stored verdict. */
export function verdictText(s: SustainabilityComparison): string {
  const energy =
    s.more_energy === 'equal'
      ? 'Both used the same energy'
      : `${s.more_energy} used more energy (+${formatEnergy(s.energy_difference_kwh)})`
  let co2: string
  if (s.more_co2e === 'equal') co2 = 'the same CO₂e'
  else if (s.more_co2e === s.more_energy)
    co2 = `emitted more CO₂e (+${formatCo2e(s.co2e_difference_kg)})`
  else co2 = `${s.more_co2e} emitted more CO₂e (+${formatCo2e(s.co2e_difference_kg)})`
  if (s.more_co2e === 'equal') return `${energy}, with ${co2}`
  return s.more_co2e === s.more_energy ? `${energy} and ${co2}` : `${energy}; ${co2}`
}

/** "Input B has no estimate and counts as 0." for inputs without an energy estimate. */
export function noEstimateText(labels: readonly string[], prefix = 'Input'): string | null {
  if (labels.length === 0) return null
  if (labels.length === 1) return `${prefix} ${labels[0]} has no estimate and counts as 0.`
  return `${prefix}s ${labels.join(', ')} have no estimate and count as 0.`
}
