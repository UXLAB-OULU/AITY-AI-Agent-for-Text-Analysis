<!-- Compare / Synthesise buttons with the rules and hint text of decision 8. -->
<script setup lang="ts">
import Button from 'primevue/button'
import { computed } from 'vue'

import { useWorkspaceContext } from '@/composables/workspaceContext'
import { selectionState } from '@/lib/selection'
import { useWorkspaceStore } from '@/stores/workspace'

const ws = useWorkspaceStore()
const context = useWorkspaceContext()

const state = computed(() =>
  selectionState(
    context.ticked.value.flatMap((id) => {
      const a = ws.analysesById.get(id)
      return a ? [a] : []
    }),
  ),
)
</script>

<template>
  <div class="action-bar">
    <!-- a wrapper carries the tooltip, since a disabled button gets no hover events -->
    <span v-tooltip.bottom="state.compareTip">
      <Button
        label="Compare"
        icon="pi pi-arrows-h"
        :disabled="!state.canCompare"
        @click="context.openCompare"
      />
    </span>
    <span v-tooltip.bottom="state.synthesiseTip">
      <Button
        label="Synthesise"
        icon="pi pi-sitemap"
        :disabled="!state.canSynthesise"
        @click="context.openSynthesise"
      />
    </span>
    <span class="meta" aria-live="polite">{{ state.status }}</span>
    <span class="spacer" />
    <Button
      v-if="state.count > 0"
      label="Clear selection"
      text
      size="small"
      severity="secondary"
      @click="context.clearTicks"
    />
  </div>
</template>

<style scoped>
.action-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
</style>
