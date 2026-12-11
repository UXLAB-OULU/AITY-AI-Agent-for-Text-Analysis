import { describe, expect, it } from 'vitest'

import {
  formatCo2e,
  formatDuration,
  formatEnergy,
  formatNumber,
  formatQueuePosition,
  plural,
} from './format'

describe('format', () => {
  it('formats energy from kWh', () => {
    expect(formatEnergy(null)).toBeNull()
    expect(formatEnergy(0)).toBe('0 Wh')
    expect(formatEnergy(0.0019)).toBe('1.9 Wh')
    expect(formatEnergy(0.0000004)).toBe('0.4 mWh')
    expect(formatEnergy(2.5)).toBe('2.5 kWh')
  })

  it('formats CO2e from kg', () => {
    expect(formatCo2e(undefined)).toBeNull()
    expect(formatCo2e(0.00005)).toBe('0.05 g')
    expect(formatCo2e(0.0000031)).toBe('3.1 mg')
  })

  it('formats durations', () => {
    expect(formatDuration(2.43)).toBe('2.4 s')
    expect(formatDuration(42)).toBe('42 s')
    expect(formatDuration(511)).toBe('8 min 31 s')
    expect(formatDuration(3780)).toBe('1 h 3 min')
  })

  it('shows the queue position only (decision 13)', () => {
    expect(formatQueuePosition(null)).toBeNull()
    expect(formatQueuePosition(1)).toBe('Next in line')
    expect(formatQueuePosition(2)).toBe('1 job ahead of you')
    expect(formatQueuePosition(4)).toBe('3 jobs ahead of you')
  })

  it('formats counts', () => {
    expect(formatNumber(7240)).toBe('7,240')
    expect(plural(1, 'document')).toBe('1 document')
    expect(plural(12, 'document')).toBe('12 documents')
  })
})
