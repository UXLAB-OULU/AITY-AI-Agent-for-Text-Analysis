<!-- API keys: one row per cloud provider with mask, Check, Replace and Delete. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Message from 'primevue/message'
import Tag from 'primevue/tag'
import { onMounted, ref } from 'vue'

import { ApiError } from '@/api/client'
import type { CloudProviderName } from '@/api/types'
import ApiKeyDialog from '@/components/ApiKeyDialog.vue'
import AppHeader from '@/components/AppHeader.vue'
import { errorText } from '@/lib/messages'
import { CLOUD_PROVIDERS, useApiKeysStore } from '@/stores/apikeys'
import { useProvidersStore } from '@/stores/providers'

const store = useApiKeysStore()
const providers = useProvidersStore()

const loadError = ref<string | null>(null)
const rowError = ref<Partial<Record<CloudProviderName, string>>>({})
const checking = ref<CloudProviderName | null>(null)
const deleting = ref<CloudProviderName | null>(null)
const dialogOpen = ref(false)
const dialogProvider = ref<CloudProviderName | null>(null)

onMounted(async () => {
  try {
    await Promise.all([store.load(), providers.ensureLoaded()])
  } catch (e) {
    loadError.value = errorText(e)
  }
})

function openDialog(provider: CloudProviderName): void {
  dialogProvider.value = provider
  dialogOpen.value = true
}

async function check(provider: CloudProviderName): Promise<void> {
  checking.value = provider
  rowError.value = { ...rowError.value, [provider]: undefined }
  try {
    await store.check(provider)
  } finally {
    checking.value = null
  }
}

async function remove(provider: CloudProviderName): Promise<void> {
  deleting.value = provider
  rowError.value = { ...rowError.value, [provider]: undefined }
  try {
    await store.remove(provider)
  } catch (e) {
    const message =
      e instanceof ApiError && e.code === 'api_key_in_use'
        ? `This ${providers.providerLabel(provider)} key is used by a queued or running job, so it can't be deleted yet. Try again when the job has finished.`
        : errorText(e)
    rowError.value = { ...rowError.value, [provider]: message }
  } finally {
    deleting.value = null
  }
}
</script>

<template>
  <div class="page">
    <AppHeader page-name="API keys" />
    <main class="page-body narrow stack">
      <h1 class="h1">API keys</h1>
      <p class="t2 sm">
        Cloud models run with your own key. Keys are encrypted on our server and never shown again;
        only a mask is listed. AITY Built-in needs no key.
      </p>
      <Message v-if="loadError" severity="error">{{ loadError }}</Message>

      <div v-else class="card keys">
        <div v-for="p in CLOUD_PROVIDERS" :key="p" class="key-row">
          <div class="row-flex">
            <span class="strong name">{{ providers.providerLabel(p) }}</span>
            <template v-if="store.keyFor(p)">
              <code class="mask">{{ store.keyFor(p)!.mask }}</code>
              <Tag v-if="store.checks[p]?.state === 'valid'" severity="success" value="valid" />
              <Tag
                v-else-if="store.checks[p]?.state === 'rejected'"
                severity="danger"
                value="rejected"
              />
              <Tag
                v-else-if="store.checks[p]?.state === 'unknown'"
                severity="warn"
                value="not checked"
              />
              <span class="spacer" />
              <Button
                label="Check"
                size="small"
                severity="secondary"
                variant="outlined"
                :loading="checking === p"
                @click="check(p)"
              />
              <Button
                label="Replace"
                size="small"
                severity="secondary"
                variant="outlined"
                @click="openDialog(p)"
              />
              <Button
                label="Delete"
                size="small"
                severity="danger"
                variant="outlined"
                :loading="deleting === p"
                @click="remove(p)"
              />
            </template>
            <template v-else-if="store.loaded">
              <span class="t3 sm">Not set</span>
              <span class="spacer" />
              <Button label="Add key" size="small" icon="pi pi-plus" @click="openDialog(p)" />
            </template>
          </div>
          <Message v-if="store.checks[p]?.state === 'rejected'" severity="error" size="small">
            {{ providers.providerLabel(p) }} didn't accept this key. Replace it with a valid one.
          </Message>
          <Message v-else-if="store.checks[p]?.state === 'unknown'" severity="warn" size="small">
            {{ (store.checks[p] as { message: string }).message }}
          </Message>
          <Message v-if="rowError[p]" severity="error" size="small">{{ rowError[p] }}</Message>
        </div>
      </div>
      <p class="meta">Check calls the provider once. Saving does not check the key.</p>
    </main>

    <ApiKeyDialog
      v-model:visible="dialogOpen"
      :provider="dialogProvider"
      :provider-name="dialogProvider ? providers.providerLabel(dialogProvider) : ''"
      :replacing="!!(dialogProvider && store.keyFor(dialogProvider))"
    />
  </div>
</template>

<style scoped>
.narrow {
  max-width: 800px;
}
.keys {
  overflow: hidden;
}
.key-row {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--line);
}
.key-row:first-child {
  border-top: 0;
}
.name {
  width: 160px;
}
.mask {
  font-family: var(--mono);
  font-size: 13px;
}
</style>
