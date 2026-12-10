<!-- Failed result: the error, its failure_kind and Retry when the output was broken or cut off. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Message from 'primevue/message'
import { computed, ref } from 'vue'

import type { FailureKind, JobKind } from '@/api/types'
import { errorText, failureKindText, isRetryable } from '@/lib/messages'
import { notify } from '@/lib/notify'
import { useWorkspaceStore } from '@/stores/workspace'

const props = defineProps<{
  kind: JobKind
  id: string
  error: string | null
  failureKind: FailureKind | null
  /** Made with an inactive Built-in model (ADR-009): no retry. */
  viewOnly?: boolean
}>()

const ws = useWorkspaceStore()
const busy = ref(false)

const retryable = computed(() => !props.viewOnly && isRetryable(props.failureKind))
const running = computed(() => ws.jobs.some((j) => j.retry_of === props.id))
const text = computed(() => {
  const what = failureKindText(props.failureKind) ?? props.error ?? 'The run failed'
  return props.failureKind && props.failureKind !== 'other'
    ? `${what} (${props.failureKind}).`
    : `${what}.`
})

async function retry(): Promise<void> {
  busy.value = true
  try {
    await ws.retry(props.kind, props.id)
  } catch (e) {
    notify({ severity: 'error', summary: "Couldn't retry", detail: errorText(e) })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Message severity="error">
    <div class="row-flex failed">
      <span>
        {{ text }}
        <template v-if="retryable"
          >Retry runs the same input again with a stricter instruction.</template
        >
      </span>
      <span class="spacer" />
      <Button
        v-if="retryable"
        :label="running ? 'Retrying…' : 'Retry'"
        size="small"
        severity="secondary"
        variant="outlined"
        :loading="busy"
        :disabled="running"
        @click="retry"
      />
    </div>
  </Message>
</template>

<style scoped>
.failed {
  width: 100%;
}
</style>
