<!-- Placeholder row for a queued or running analysis job: spinner, position (decision 13), Cancel. -->
<script setup lang="ts">
import Button from 'primevue/button'
import { ref } from 'vue'

import type { JobOut } from '@/api/types'
import StatusTag from '@/components/results/StatusTag.vue'
import { formatQueuePosition } from '@/lib/format'
import { errorText } from '@/lib/messages'
import { notify } from '@/lib/notify'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

defineProps<{ job: JobOut }>()

const ws = useWorkspaceStore()
const providers = useProvidersStore()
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
  <div class="job" role="treeitem">
    <div class="row-flex">
      <i class="pi pi-spin pi-spinner spinner" aria-hidden="true" />
      <StatusTag :status="job.status" />
      <span class="clamp-1">
        {{ providers.shortLabel(job.provider, job.model)
        }}<template v-if="job.retry_of"> · retry</template>
      </span>
    </div>
    <div v-if="job.status === 'queued'" class="row-flex sub">
      <span class="meta">{{ formatQueuePosition(job.queue_position) }}</span>
      <span class="spacer" />
      <Button
        label="Cancel"
        size="small"
        text
        severity="secondary"
        :loading="busy"
        @click="cancel(job.id)"
      />
    </div>
  </div>
</template>

<style scoped>
.job {
  padding: 6px 8px 6px 32px;
  font-size: 13px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.spinner {
  font-size: 12px;
  color: var(--text-3);
}
.sub {
  padding-left: 20px;
}
</style>
