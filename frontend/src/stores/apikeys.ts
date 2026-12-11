// The user's stored API keys (masks only) and the result of the last Check per provider.
import { defineStore } from 'pinia'
import { ref } from 'vue'

import { ApiError } from '@/api/client'
import { apiKeysApi } from '@/api/endpoints'
import type { ApiKeyOut, CloudProviderName } from '@/api/types'
import { errorText } from '@/lib/messages'

export type CheckResult =
  | { state: 'valid' }
  | { state: 'rejected'; message: string }
  | { state: 'unknown'; message: string }

export const CLOUD_PROVIDERS: readonly CloudProviderName[] = ['gemini', 'openai', 'anthropic']

export const useApiKeysStore = defineStore('apikeys', () => {
  const keys = ref<ApiKeyOut[]>([])
  const loaded = ref(false)
  const checks = ref<Partial<Record<CloudProviderName, CheckResult>>>({})

  async function load(): Promise<void> {
    keys.value = await apiKeysApi.list()
    loaded.value = true
  }

  function keyFor(provider: string): ApiKeyOut | undefined {
    return keys.value.find((k) => k.provider === provider)
  }

  /** Store or replace a key; the plaintext is sent once and never read back. */
  async function save(provider: CloudProviderName, apiKey: string): Promise<void> {
    const saved = await apiKeysApi.save(provider, apiKey)
    keys.value = [...keys.value.filter((k) => k.provider !== provider), saved]
    delete checks.value[provider]
  }

  async function remove(provider: CloudProviderName): Promise<void> {
    await apiKeysApi.remove(provider)
    keys.value = keys.value.filter((k) => k.provider !== provider)
    delete checks.value[provider]
  }

  /** Ask the provider once whether it accepts the stored key. */
  async function check(provider: CloudProviderName): Promise<CheckResult> {
    let result: CheckResult
    try {
      await apiKeysApi.check(provider)
      result = { state: 'valid' }
    } catch (error) {
      if (error instanceof ApiError && error.code === 'provider_auth') {
        result = { state: 'rejected', message: error.message }
      } else {
        result = { state: 'unknown', message: errorText(error) }
      }
    }
    checks.value = { ...checks.value, [provider]: result }
    return result
  }

  function reset(): void {
    keys.value = []
    loaded.value = false
    checks.value = {}
  }

  return { keys, loaded, checks, load, keyFor, save, remove, check, reset }
})
