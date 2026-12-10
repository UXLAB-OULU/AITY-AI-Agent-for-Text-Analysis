<!-- Add or replace one provider's API key: masked input, sent once, never read back (ADR-005). -->
<script setup lang="ts">
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import Password from 'primevue/password'
import { computed, ref, watch } from 'vue'

import type { CloudProviderName } from '@/api/types'
import { errorText } from '@/lib/messages'
import { useApiKeysStore } from '@/stores/apikeys'

const KEY_MAX = 4096

const visible = defineModel<boolean>('visible', { required: true })
const props = defineProps<{
  provider: CloudProviderName | null
  providerName: string
  replacing: boolean
}>()

const store = useApiKeysStore()
const apiKey = ref('')
const busy = ref(false)
const error = ref<string | null>(null)

const valid = computed(() => apiKey.value.trim().length > 0)

// The plaintext lives only while the dialog is open.
watch(visible, () => {
  apiKey.value = ''
  error.value = null
})

async function save(): Promise<void> {
  if (!props.provider || !valid.value) return
  busy.value = true
  error.value = null
  try {
    await store.save(props.provider, apiKey.value.trim())
    visible.value = false
  } catch (e) {
    error.value = errorText(e)
  } finally {
    apiKey.value = ''
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="`${replacing ? 'Replace' : 'Add'} ${providerName} key`"
    class="aity-dialog"
    :draggable="false"
  >
    <form class="dialog-body" autocomplete="off" @submit.prevent="save">
      <label class="field">
        API key
        <Password
          v-model="apiKey"
          :feedback="false"
          toggle-mask
          :input-props="{ autocomplete: 'off', maxlength: KEY_MAX, spellcheck: false }"
          fluid
        />
        <span class="help"
          >Stored encrypted. After saving you'll only see a mask such as sk-proj-…wxyz.</span
        >
      </label>
      <Message v-if="error" severity="error" size="small">{{ error }}</Message>
      <div class="dialog-actions">
        <Button label="Cancel" severity="secondary" variant="outlined" @click="visible = false" />
        <Button type="submit" label="Save key" :loading="busy" :disabled="!valid" />
      </div>
    </form>
  </Dialog>
</template>
