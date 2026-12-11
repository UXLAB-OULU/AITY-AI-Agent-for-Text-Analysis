<!-- Create or edit a session: name (required) and an optional description. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Textarea from 'primevue/textarea'
import { computed, ref, watch } from 'vue'

import type { SessionCreate, SessionOut } from '@/api/types'
import { errorText } from '@/lib/messages'

const NAME_MAX = 200
const DESCRIPTION_MAX = 2000

const visible = defineModel<boolean>('visible', { required: true })
const props = defineProps<{
  /** The session to edit; omitted for "New session". */
  session?: SessionOut | null
  /** Saves the form; throws an ApiError to keep the dialog open with the message. */
  save: (body: SessionCreate) => Promise<unknown>
}>()

const name = ref('')
const description = ref('')
const busy = ref(false)
const error = ref<string | null>(null)

const editing = computed(() => !!props.session)
const valid = computed(() => name.value.trim().length > 0)

watch(visible, (open) => {
  if (!open) return
  name.value = props.session?.name ?? ''
  description.value = props.session?.description ?? ''
  error.value = null
})

async function submit(): Promise<void> {
  if (!valid.value) return
  busy.value = true
  error.value = null
  try {
    await props.save({ name: name.value.trim(), description: description.value.trim() || null })
    visible.value = false
  } catch (e) {
    error.value = errorText(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="editing ? 'Edit session' : 'New session'"
    class="aity-dialog"
    :draggable="false"
  >
    <form class="dialog-body" @submit.prevent="submit">
      <label class="field">
        Name
        <InputText v-model="name" :maxlength="NAME_MAX" autofocus fluid />
      </label>
      <label class="field">
        <span>Description <span class="t3">(optional)</span></span>
        <Textarea v-model="description" :maxlength="DESCRIPTION_MAX" rows="3" auto-resize fluid />
      </label>
      <Message v-if="error" severity="error" size="small">{{ error }}</Message>
      <div class="dialog-actions">
        <Button label="Cancel" severity="secondary" variant="outlined" @click="visible = false" />
        <Button
          type="submit"
          :label="editing ? 'Save' : 'Create session'"
          :loading="busy"
          :disabled="!valid"
        />
      </div>
    </form>
  </Dialog>
</template>
