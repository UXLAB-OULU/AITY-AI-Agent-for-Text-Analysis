// Display formatting for dates, counts, energy, CO2e and durations (fixed en-GB locale).

const LOCALE = 'en-GB'

const dateFmt = new Intl.DateTimeFormat(LOCALE, { day: 'numeric', month: 'short', year: 'numeric' })
const shortDateFmt = new Intl.DateTimeFormat(LOCALE, { day: 'numeric', month: 'short' })
const timeFmt = new Intl.DateTimeFormat(LOCALE, { hour: '2-digit', minute: '2-digit' })
const numberFmt = new Intl.NumberFormat(LOCALE)

/** "9 Dec 2026" */
export function formatDate(iso: string): string {
  return dateFmt.format(new Date(iso))
}

/** "14:02" */
export function formatTime(iso: string): string {
  return timeFmt.format(new Date(iso))
}

/** "9 Dec 14:02" */
export function formatShortDateTime(iso: string): string {
  return `${shortDateFmt.format(new Date(iso))} ${formatTime(iso)}`
}

/** "9 Dec 2026, 12:15–12:24" (end time only when it differs from the start). */
export function formatTimeRange(startIso: string, endIso: string): string {
  const start = `${formatDate(startIso)}, ${formatTime(startIso)}`
  const end = formatTime(endIso)
  return end === formatTime(startIso) ? start : `${start}–${end}`
}

/** "7,240" */
export function formatNumber(n: number): string {
  return numberFmt.format(n)
}

function significant(value: number): string {
  return new Intl.NumberFormat(LOCALE, { maximumSignificantDigits: 2 }).format(value)
}

/** Energy from kWh: "1.9 Wh", "0.42 mWh"; null when there is no estimate. */
export function formatEnergy(kwh: number | null | undefined): string | null {
  if (kwh === null || kwh === undefined) return null
  const wh = kwh * 1000
  if (wh === 0) return '0 Wh'
  if (Math.abs(wh) >= 1000) return `${significant(wh / 1000)} kWh`
  if (Math.abs(wh) >= 0.1) return `${significant(wh)} Wh`
  return `${significant(wh * 1000)} mWh`
}

/** CO2e from kg: "0.05 g", "3.1 mg", "1.2 kg"; null when there is no estimate. */
export function formatCo2e(kg: number | null | undefined): string | null {
  if (kg === null || kg === undefined) return null
  const g = kg * 1000
  if (g === 0) return '0 g'
  if (Math.abs(g) >= 1000) return `${significant(g / 1000)} kg`
  if (Math.abs(g) >= 0.01) return `${significant(g)} g`
  return `${significant(g * 1000)} mg`
}

/** "8 min 31 s", "2.4 s", "1 h 3 min" */
export function formatDuration(seconds: number): string {
  if (seconds < 10)
    return `${new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 1 }).format(seconds)} s`
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h} h ${m} min`
  if (m > 0) return `${m} min ${s} s`
  return `${s} s`
}

/**
 * Queue text from the API's position (decision 13: position only, no time estimate).
 * Position 1 is the next queued job; the running job, if any, is not counted.
 */
export function formatQueuePosition(position: number | null): string | null {
  if (position === null) return null
  if (position <= 1) return 'Next in line'
  const ahead = position - 1
  return `${ahead} ${ahead === 1 ? 'job' : 'jobs'} ahead of you`
}

/** "4 documents", "1 document" */
export function plural(count: number, noun: string): string {
  return `${formatNumber(count)} ${noun}${count === 1 ? '' : 's'}`
}
