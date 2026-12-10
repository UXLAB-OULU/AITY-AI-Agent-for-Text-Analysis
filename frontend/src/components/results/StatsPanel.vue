<!-- Row of figures (energy, CO2e, tokens, time ...) with the methodology chip and its tooltip. -->
<script setup lang="ts">
import type { EstimationSource } from '@/api/types'
import type { Stat } from '@/lib/results'
import { methodLabel, methodTooltip } from '@/lib/sustainability'

defineProps<{
  stats: Stat[]
  /** Methodology of the energy figures; undefined hides the chip. */
  source?: EstimationSource | null
  note?: string
}>()
</script>

<template>
  <div class="card stats">
    <div v-for="s in stats" :key="s.label" class="stat-box">
      <span class="stat-label">{{ s.label }}</span>
      <span :class="s.small ? 'stat-sm' : 'stat'">{{ s.value }}</span>
    </div>
    <span class="spacer" />
    <span
      v-if="source !== undefined"
      v-tooltip.left="methodTooltip(source)"
      class="method"
      tabindex="0"
    >
      {{ methodLabel(source) }} <i class="pi pi-info-circle" />
    </span>
    <p v-if="note" class="meta note">{{ note }}</p>
  </div>
</template>

<style scoped>
.stats {
  padding: 16px;
  display: flex;
  align-items: flex-start;
  gap: 32px;
  flex-wrap: wrap;
}
.stat-box {
  display: flex;
  flex-direction: column;
}
.stat-label {
  font-size: 12px;
  line-height: 16px;
  color: var(--text-3);
}
.stat {
  font-size: 20px;
  line-height: 28px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.stat-sm {
  font-size: 14px;
  line-height: 28px;
  font-variant-numeric: tabular-nums;
}
.method {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: 6px;
  font-size: 12px;
  color: var(--text-2);
  cursor: help;
}
.note {
  flex-basis: 100%;
}
</style>
