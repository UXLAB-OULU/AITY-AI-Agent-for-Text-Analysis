import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { providersApi } from '@/api/endpoints'
import type { ProviderOut } from '@/api/types'

import { useProvidersStore } from './providers'

const model = (id: string, display_name: string) => ({
  id,
  display_name,
  tier: 'fast',
  default: true,
  context_window: 16384,
  max_input_words: id === 'qwen3.5:4b' ? 5000 : null,
  max_input_chars: null,
  latency_hint: '',
})

const CATALOGUE: ProviderOut[] = [
  {
    name: 'gemini',
    display_name: 'Google Gemini',
    requires_api_key: true,
    models: [model('gemini-3.6-flash', 'Gemini 3.6 Flash')],
  },
  {
    name: 'ollama',
    display_name: 'AITY Built-in',
    requires_api_key: false,
    models: [model('qwen3.5:4b', 'Qwen 3.5 4B')],
  },
]

describe('providers store', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('loads the catalogue once and builds labels', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue(CATALOGUE)
    const store = useProvidersStore()
    await Promise.all([store.ensureLoaded(), store.ensureLoaded()])
    await store.ensureLoaded()
    expect(list).toHaveBeenCalledOnce()
    expect(store.shortLabel('ollama', 'qwen3.5:4b')).toBe('AITY Built-in')
    expect(store.shortLabel('gemini', 'gemini-3.6-flash')).toBe('Gemini 3.6 Flash')
    expect(store.fullLabel('ollama', 'qwen3.5:4b')).toBe('AITY Built-in · Qwen 3.5 4B')
    expect(store.builtinMaxWords()).toBe(5000)
  })

  it('marks results of a Built-in model the operator no longer runs as view-only (ADR-009)', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue(CATALOGUE)
    const store = useProvidersStore()
    expect(store.isInactiveModel('ollama', 'gemma3:4b')).toBe(false) // unknown until loaded
    await store.ensureLoaded()
    expect(store.isInactiveModel('ollama', 'gemma3:4b')).toBe(true)
    expect(store.isInactiveModel('ollama', 'qwen3.5:4b')).toBe(false)
    expect(store.isInactiveModel('gemini', 'gemini-old')).toBe(false) // cloud models are not pinned
    expect(store.fullLabel('ollama', 'gemma3:4b')).toBe('AITY Built-in · gemma3:4b')
  })
})
