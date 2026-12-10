<!-- Status tag for results (ok / partial / failed), jobs (queued / running) and deleted inputs. -->
<script setup lang="ts">
import Tag from 'primevue/tag'
import { computed } from 'vue'

export type TagStatus = 'ok' | 'partial' | 'failed' | 'queued' | 'running' | 'finished' | 'missing'

const props = defineProps<{ status: TagStatus }>()

const SEVERITY: Record<TagStatus, string> = {
  ok: 'success',
  partial: 'warn',
  failed: 'danger',
  queued: 'secondary',
  running: 'secondary',
  finished: 'secondary',
  missing: 'secondary',
}

const severity = computed(() => SEVERITY[props.status])
</script>

<template>
  <Tag :severity="severity" :value="status" class="status-tag" />
</template>

<style scoped>
.status-tag {
  font-size: 12px;
  font-weight: 500;
  padding: 0 6px;
  height: 20px;
  border-radius: 4px;
  flex: none;
}
</style>
