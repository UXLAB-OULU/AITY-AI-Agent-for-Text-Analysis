<!-- Analyse one document (decision 7): model choice, input-limit warning, then 202 + polling. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import { computed, ref, watch } from 'vue'

import { ApiError } from '@/api/client'
import type { DocumentOut } from '@/api/types'
import { formatNumber } from '@/lib/format'
import { errorText } from '@/lib/messages'
import { useApiKeysStore } from '@/stores/apikeys'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

import ModelPicker, { type ModelChoice } from './ModelPicker.vue'

const visible = defineModel<boolean>('visible', { required: true })
const props = defineProps<{ document: DocumentOut | null }>()

const ws = useWorkspaceStore()
const providers = useProvidersStore()
const keys = useApiKeysStore()

const choice = ref<ModelChoice | null>(null)
const busy = ref(false)
const error = ref<ApiError | null>(null)

watch(visible, (open) => {
  if (open) error.value = null
})

/** Warn before submit when the text is above the model's input limit (ADR-007; the rest is left out). */
const overLimit = computed(() => {
  const doc = props.document
  if (!doc || !choice.value) return null
  const model = providers.model(choice.value.provider, choice.value.model)
  if (!model) return null
  const label = providers.shortLabel(choice.value.provider, choice.value.model)
  if (model.max_input_words && doc.word_count !== null && doc.word_count > model.max_input_words)
    return `This document has ${formatNumber(doc.word_count)} words. ${label} reads about ${formatNumber(model.max_input_words)} words; the rest is left out.`
  if (model.max_input_chars && doc.char_count > model.max_input_chars)
    return `This document is longer than ${label} can read at once; the end is left out.`
  return null
})

async function run(): Promise<void> {
  if (!props.document || !choice.value) return
  busy.value = true
  error.value = null
  try {
    await ws.analyse(props.document.id, choice.value.provider, choice.value.model)
    visible.value = false
  } catch (e) {
    error.value = e instanceof ApiError ? e : new ApiError(0, 'unknown', errorText(e))
    if (error.value.code === 'missing_api_key') await keys.load().catch(() => undefined)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="`Analyse ${document?.original_filename ?? ''}`"
    class="aity-dialog"
    :draggable="false"
  >
    <div class="dialog-body">
      <ModelPicker v-model="choice" />
      <Message v-if="overLimit" severity="warn" size="small">{{ overLimit }}</Message>
      <!-- missing_api_key: the model picker shows the warning once the key list is re-read -->
      <Message v-if="error && error.code !== 'missing_api_key'" severity="error" size="small">
        {{ errorText(error) }}
      </Message>
      <div class="dialog-actions">
        <Button label="Cancel" severity="secondary" variant="outlined" @click="visible = false" />
        <Button label="Run analysis" :loading="busy" :disabled="!choice" @click="run" />
      </div>
    </div>
  </Dialog>
</template>
