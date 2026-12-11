// The user's sessions for the home page, in the API's order (most recently changed first).
import { defineStore } from 'pinia'
import { ref } from 'vue'

import { PAGE_SIZE, sessionsApi } from '@/api/endpoints'
import type { SessionCreate, SessionOut, SessionUpdate } from '@/api/types'

export const useSessionsStore = defineStore('sessions', () => {
  const items = ref<SessionOut[]>([])
  const loaded = ref(false)
  const loading = ref(false)

  /** Read every page of GET /sessions. */
  async function load(): Promise<void> {
    loading.value = true
    try {
      const all: SessionOut[] = []
      for (let offset = 0; ; offset += PAGE_SIZE) {
        const page = await sessionsApi.list(offset)
        all.push(...page)
        if (page.length < PAGE_SIZE) break
      }
      items.value = all
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  async function create(body: SessionCreate): Promise<SessionOut> {
    const session = await sessionsApi.create(body)
    items.value = [session, ...items.value]
    return session
  }

  async function update(sid: string, body: SessionUpdate): Promise<SessionOut> {
    const session = await sessionsApi.update(sid, body)
    items.value = [session, ...items.value.filter((s) => s.id !== sid)]
    return session
  }

  async function remove(sid: string): Promise<void> {
    await sessionsApi.remove(sid)
    items.value = items.value.filter((s) => s.id !== sid)
  }

  /** Forget everything (logout). */
  function reset(): void {
    items.value = []
    loaded.value = false
  }

  return { items, loaded, loading, load, create, update, remove, reset }
})
