<!-- Delete confirmation listing what is deleted with it (ADR-010); a 409 switches to the blocked variant. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Message from 'primevue/message'
import { computed, ref, watch } from 'vue'

import { ApiError } from '@/api/client'
import StatusTag from '@/components/results/StatusTag.vue'
import { useLabels } from '@/composables/useLabels'
import { formatQueuePosition } from '@/lib/format'
import { errorText } from '@/lib/messages'
import { useWorkspaceStore } from '@/stores/workspace'

const BLOCKED_CODES = new Set(['has_queued_jobs', 'has_running_job'])

const visible = defineModel<boolean>('visible', { required: true })
const props = defineProps<{
  /** "Delete this analysis?" */
  title: string
  /** What is being deleted, e.g. "Analysis of a.pdf (Gemini 3.6 Flash)." */
  intro: string
  /** One line per comparison, synthesis or analysis deleted with it. */
  dependants?: string[]
  /** Name used in the blocked title: "Can't delete <subject> yet". */
  subject: string
  /** Performs the delete; an ApiError 409 shows the blocking jobs. */
  action: () => Promise<void>
}>()

const ws = useWorkspaceStore()
const labels = useLabels()

const busy = ref(false)
const error = ref<string | null>(null)
const blockedIds = ref<string[] | null>(null)
const blockedMessage = ref('')

watch(visible, (open) => {
  if (open) {
    error.value = null
    blockedIds.value = null
  }
})

/** The blocking jobs this page knows about (the open session's jobs). */
const blockingJobs = computed(() =>
  (blockedIds.value ?? []).flatMap((id) => ws.jobs.filter((j) => j.id === id)),
)
const unknownBlocking = computed(() => (blockedIds.value?.length ?? 0) - blockingJobs.value.length)
const header = computed(() =>
  blockedIds.value ? `Can't delete ${props.subject} yet` : props.title,
)

async function confirm(): Promise<void> {
  busy.value = true
  error.value = null
  try {
    await props.action()
    visible.value = false
  } catch (e) {
    if (e instanceof ApiError && BLOCKED_CODES.has(e.code)) {
      blockedIds.value = e.jobIds
      blockedMessage.value = e.message
    } else {
      error.value = errorText(e)
    }
  } finally {
    busy.value = false
  }
}

async function cancelJob(jobId: string): Promise<void> {
  try {
    await ws.cancelJob(jobId)
    blockedIds.value = (blockedIds.value ?? []).filter((id) => id !== jobId)
  } catch (e) {
    error.value = errorText(e)
  }
}
</script>

<template>
  <Dialog v-model:visible="visible" modal :header="header" class="aity-dialog" :draggable="false">
    <div v-if="!blockedIds" class="dialog-body">
      <p class="sm">
        {{ intro }}
        <template v-if="dependants?.length">These are deleted with it:</template>
      </p>
      <ul v-if="dependants?.length" class="cascade-list">
        <li v-for="line in dependants" :key="line">{{ line }}</li>
      </ul>
      <Message v-if="error" severity="error" size="small">{{ error }}</Message>
      <div class="dialog-actions">
        <Button label="Cancel" severity="secondary" variant="outlined" @click="visible = false" />
        <Button label="Delete" severity="danger" :loading="busy" @click="confirm" />
      </div>
    </div>

    <div v-else class="dialog-body">
      <p class="sm">
        {{ blockingJobs.length || unknownBlocking ? blockedMessage : 'No job blocks it any more.' }}
      </p>
      <div v-for="job in blockingJobs" :key="job.id" class="pick">
        <StatusTag :status="job.status" />
        <span class="clamp-1">{{ labels.jobTitle(job) }}</span>
        <span v-if="job.status === 'queued'" class="meta">
          · {{ formatQueuePosition(job.queue_position) }}
        </span>
        <span class="spacer" />
        <Button
          v-if="job.status === 'queued'"
          label="Cancel job"
          size="small"
          severity="secondary"
          variant="outlined"
          @click="cancelJob(job.id)"
        />
      </div>
      <p v-if="unknownBlocking > 0" class="meta">
        {{ unknownBlocking }} more {{ unknownBlocking === 1 ? 'job' : 'jobs' }} in this session.
        Open the session to cancel queued jobs.
      </p>
      <p v-if="blockingJobs.length === 0 && unknownBlocking === 0" class="meta">
        A running job can't be cancelled; wait for it to finish, then try again.
      </p>
      <p v-else class="meta">A running job can't be cancelled; wait for it to finish.</p>
      <Message v-if="error" severity="error" size="small">{{ error }}</Message>
      <div class="dialog-actions">
        <Button label="Close" severity="secondary" variant="outlined" @click="visible = false" />
        <Button label="Try again" severity="danger" :loading="busy" @click="confirm" />
      </div>
    </div>
  </Dialog>
</template>
