// Toasts from stores: stores call notify(), App.vue forwards each message to PrimeVue's Toast.

export interface Notice {
  severity: 'success' | 'info' | 'warn' | 'error'
  summary: string
  detail?: string
}

type Listener = (notice: Notice) => void
let listener: Listener | null = null

/** App.vue registers the Toast bridge once. */
export function setNotifyListener(fn: Listener | null): void {
  listener = fn
}

/** Show a toast (no-op before the app is mounted, e.g. in unit tests). */
export function notify(notice: Notice): void {
  listener?.(notice)
}
