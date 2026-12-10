<!-- Card for a queued or running job at the top of the results list (position only, decision 13). -->
<script setup lang="ts">
import Button from 'primevue/button'
import ProgressSpinner from 'primevue/progressspinner'
import { ref } from 'vue'

import type { JobOut } from '@/api/types'
import StatusTag from '@/components/results/StatusTag.vue'
import { useLabels } from '@/composables/useLabels'
import { formatQueuePosition } from '@/lib/format'
import { errorText } from '@/lib/messages'
import { notify } from '@/lib/notify'
import { useWorkspaceStore } from '@/stores/workspace'

defineProps<{ job: JobOut }>()

const ws = useWorkspaceStore()
const labels = useLabels()
const busy = ref(false)

async function cancel(jobId: string): Promise<void> {
  busy.value = true
  try {
    await ws.cancelJob(jobId)
  } catch (e) {
    notify({ severity: 'error', summary: "Couldn't cancel the job", detail: errorText(e) })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="card sunk job-card">
    <ProgressSpinner v-if="job.status === 'running'" class="spin" stroke-width="6" />
    <StatusTag v-else :status="job.status" />
    <span class="strong sm clamp-1">
      {{ labels.jobTitle(job) }}<template v-if="job.retry_of"> · retry</template>
    </span>
    <span class="spacer" />
    <span v-if="job.status === 'running'" class="meta">Running</span>
    <template v-else>
      <span class="meta">{{ formatQueuePosition(job.queue_position) }}</span>
      <Button
        label="Cancel"
        size="small"
        severity="secondary"
        variant="outlined"
        :loading="busy"
        @click="cancel(job.id)"
      />
    </template>
  </div>
</template>

<style scoped>
.job-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  min-height: 52px;
}
.spin {
  width: 18px;
  height: 18px;
  margin: 0;
  flex: none;
}
</style>
