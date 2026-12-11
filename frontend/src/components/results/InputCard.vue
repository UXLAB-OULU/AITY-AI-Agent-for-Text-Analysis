<!-- One input of a comparison or synthesis, read live from its analysis; `missing` once it is deleted. -->
<script setup lang="ts">
import { computed } from 'vue'

import type { ResultInputOut } from '@/api/types'
import { formatEnergy, formatShortDateTime } from '@/lib/format'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

import StatusTag from './StatusTag.vue'

const props = defineProps<{
  input: ResultInputOut
  /** Show the input's energy instead of its date (synthesis inputs). */
  showEnergy?: boolean
}>()

const ws = useWorkspaceStore()
const providers = useProvidersStore()

const analysis = computed(() => ws.analysesById.get(props.input.analysis_id))
const detail = computed(() => {
  const i = props.input
  if (i.missing || !i.provider || !i.model) return ''
  const model = providers.shortLabel(i.provider, i.model)
  if (props.showEnergy)
    return `${model} · ${i.no_estimate ? 'no estimate' : formatEnergy(i.energy_kwh)}`
  return analysis.value
    ? `Analysis · ${model} · ${formatShortDateTime(analysis.value.created_at)}`
    : `Analysis · ${model}`
})
</script>

<template>
  <div class="card input">
    <div class="row-flex">
      <span class="key">{{ input.label }}</span>
      <template v-if="input.missing">
        <StatusTag status="missing" />
        <span class="sm t2">Input {{ input.label }} is no longer available</span>
      </template>
      <RouterLink
        v-else
        :to="{ name: 'analysis', params: { aid: input.analysis_id } }"
        class="strong sm clamp-1"
      >
        {{ input.document_name }}
      </RouterLink>
    </div>
    <span v-if="detail" class="meta">{{ detail }}</span>
  </div>
</template>

<style scoped>
.input {
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
</style>
