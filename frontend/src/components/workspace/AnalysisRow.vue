<!-- One analysis under its document: tick box (ok only), status, model and time; opens the result. -->
<script setup lang="ts">
import Checkbox from 'primevue/checkbox'
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import type { AnalysisResultOut } from '@/api/types'
import StatusTag from '@/components/results/StatusTag.vue'
import { useWorkspaceContext } from '@/composables/workspaceContext'
import { formatTime } from '@/lib/format'
import { failureKindText } from '@/lib/messages'
import { useProvidersStore } from '@/stores/providers'

const props = defineProps<{ analysis: AnalysisResultOut }>()

const route = useRoute()
const router = useRouter()
const providers = useProvidersStore()
const context = useWorkspaceContext()

const tickable = computed(() => props.analysis.status === 'ok')
const ticked = computed(() => context.ticked.value.includes(props.analysis.analysis_id))
const open = computed(
  () => route.name === 'analysis' && route.params.aid === props.analysis.analysis_id,
)

/** Why a partial or failed analysis cannot be ticked (decision 5). */
const reason = computed(() => {
  const a = props.analysis
  if (a.status === 'partial')
    return `Partial: ${a.error ?? 'some fields are outside their limits'}. Only ok analyses can be compared or synthesised.`
  if (a.status === 'failed')
    return `Failed: ${failureKindText(a.failure_kind) ?? a.error ?? 'no result'}. Only ok analyses can be compared or synthesised.`
  return null
})

function show(): void {
  void router.push({
    name: 'analysis',
    params: { sid: props.analysis.session_id, aid: props.analysis.analysis_id },
  })
}
</script>

<template>
  <div class="row child" :class="{ open }" role="treeitem">
    <span v-tooltip.right="reason" class="tick">
      <Checkbox
        :model-value="ticked"
        binary
        :disabled="!tickable"
        :aria-label="`Select analysis by ${providers.shortLabel(analysis.provider, analysis.model)}`"
        @update:model-value="context.toggleTick(analysis.analysis_id)"
      />
    </span>
    <button type="button" class="open-result" @click="show">
      <StatusTag :status="analysis.status" />
      <span class="clamp-1">{{ providers.shortLabel(analysis.provider, analysis.model) }}</span>
      <span class="spacer" />
      <span class="meta num">{{ formatTime(analysis.created_at) }}</span>
    </button>
  </div>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 36px;
  padding: 0 8px 0 32px;
  border-radius: 8px;
  font-size: 13px;
}
.row:hover {
  background: var(--sunk);
}
.row.open {
  background: var(--raised);
}
.tick {
  display: inline-flex;
}
.open-result {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: inherit;
  text-align: left;
  cursor: pointer;
}
</style>
