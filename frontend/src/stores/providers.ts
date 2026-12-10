// The model catalogue from GET /providers (loaded once) and the labels built from it.
import { defineStore } from 'pinia'
import { ref } from 'vue'

import { providersApi } from '@/api/endpoints'
import type { ModelOut, ProviderOut } from '@/api/types'
import { BUILTIN_PROVIDER } from '@/lib/constants'

/** Display names for providers when the catalogue is not loaded or no longer lists one. */
const PROVIDER_NAMES: Readonly<Record<string, string>> = {
  gemini: 'Google Gemini',
  openai: 'OpenAI',
  anthropic: 'Anthropic Claude',
  ollama: 'AITY Built-in',
}

export const useProvidersStore = defineStore('providers', () => {
  const providers = ref<ProviderOut[]>([])
  const loaded = ref(false)
  let pending: Promise<void> | null = null

  /** Load the catalogue once per page load (it changes only with a server restart). */
  function ensureLoaded(): Promise<void> {
    if (loaded.value) return Promise.resolve()
    pending ??= providersApi
      .list()
      .then((list) => {
        providers.value = list
        loaded.value = true
      })
      .finally(() => {
        pending = null
      })
    return pending
  }

  function provider(name: string): ProviderOut | undefined {
    return providers.value.find((p) => p.name === name)
  }

  function model(providerName: string, modelId: string): ModelOut | undefined {
    return provider(providerName)?.models.find((m) => m.id === modelId)
  }

  function providerLabel(name: string): string {
    return provider(name)?.display_name ?? PROVIDER_NAMES[name] ?? name
  }

  function modelName(providerName: string, modelId: string): string {
    return model(providerName, modelId)?.display_name ?? modelId
  }

  /** Short label for lists: "AITY Built-in" or the cloud model name ("Gemini 3.6 Flash"). */
  function shortLabel(providerName: string, modelId: string): string {
    return providerName === BUILTIN_PROVIDER
      ? providerLabel(providerName)
      : modelName(providerName, modelId)
  }

  /** Full label: "AITY Built-in · Qwen 3.5 4B". */
  function fullLabel(providerName: string, modelId: string): string {
    return `${providerLabel(providerName)} · ${modelName(providerName, modelId)}`
  }

  /**
   * True for a result made with an AITY Built-in model the operator no longer runs (ADR-009):
   * the catalogue lists only the pinned model, so such results are view-only (no retry).
   */
  function isInactiveModel(providerName: string, modelId: string): boolean {
    return loaded.value && providerName === BUILTIN_PROVIDER && !model(providerName, modelId)
  }

  /** The Built-in model's input word cap (5,000), or null when the catalogue has none. */
  function builtinMaxWords(): number | null {
    return provider(BUILTIN_PROVIDER)?.models[0]?.max_input_words ?? null
  }

  return {
    providers,
    loaded,
    ensureLoaded,
    provider,
    model,
    providerLabel,
    modelName,
    shortLabel,
    fullLabel,
    builtinMaxWords,
    isInactiveModel,
  }
})
