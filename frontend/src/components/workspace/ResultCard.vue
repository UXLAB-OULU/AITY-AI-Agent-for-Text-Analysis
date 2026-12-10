<!-- Result card in the centre list; clicking it opens the result with its own URL (decision 10). -->
<script setup lang="ts">
import Button from 'primevue/button'
import Chip from 'primevue/chip'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'

import StatusTag from '@/components/results/StatusTag.vue'
import { useLabels } from '@/composables/useLabels'
import { formatShortDateTime } from '@/lib/format'
import { errorText, failureKindText, isRetryable } from '@/lib/messages'
import { notify } from '@/lib/notify'
import { type ResultItem, resultId, resultRoute } from '@/lib/results'
import { methodLabel, methodTooltip } from '@/lib/sustainability'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

const props = defineProps<{ item: ResultItem }>()

const router = useRouter()
const ws = useWorkspaceStore()
const providers = useProvidersStore()
const labels = useLabels()
const busy = ref(false)

const row = computed(() => props.item.row)

const title = computed(() => {
  const item = props.item
  if (item.kind === 'analysis') return labels.analysisTitle(item.row)
  if (item.kind === 'comparison') return labels.comparisonTitle(item.row)
  return labels.synthesisTitle(item.row)
})

const meta = computed(() => {
  const item = props.item
  const when = formatShortDateTime(item.row.created_at)
  return item.kind === 'analysis'
    ? when
    : `${providers.shortLabel(item.row.provider, item.row.model)} · ${when}`
})

const excerpt = computed(() => {
  const item = props.item
  if (item.kind === 'analysis') return item.row.payload?.summary ?? null
  if (item.kind === 'comparison') return item.row.payload?.summary ?? null
  return item.row.payload?.synthesis ?? null
})

const keywords = computed(() =>
  props.item.kind === 'analysis' ? (props.item.row.payload?.keywords ?? []).slice(0, 3) : [],
)
const source = computed(() =>
  props.item.kind === 'analysis' ? props.item.row.sustainability.estimation_source : null,
)

/** Made with an inactive Built-in model (ADR-009): shown, never retried. */
const viewOnly = computed(() => providers.isInactiveModel(row.value.provider, row.value.model))

const problem = computed(() => {
  const r = row.value
  if (r.status === 'failed') return failureKindText(r.failure_kind) ?? r.error ?? 'Failed'
  if (r.status === 'partial') return r.error
  return null
})

function open(): void {
  void router.push(resultRoute(props.item))
}

async function retry(): Promise<void> {
  busy.value = true
  try {
    await ws.retry(props.item.kind, resultId(props.item))
  } catch (e) {
    notify({ severity: 'error', summary: "Couldn't retry", detail: errorText(e) })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <article class="card result" tabindex="0" @click="open" @keydown.enter.self="open">
    <div class="result-head">
      <StatusTag :status="row.status" />
      <span class="result-title clamp-1">{{ title }}</span>
      <span class="spacer" />
      <span v-if="viewOnly" class="meta">view only</span>
      <span class="meta num">{{ meta }}</span>
    </div>
    <p v-if="excerpt" class="sm t2 clamp-2">{{ excerpt }}</p>
    <div v-if="keywords.length || item.kind === 'analysis'" class="chips">
      <Chip v-for="k in keywords" :key="k" :label="k" />
      <span
        v-if="item.kind === 'analysis' && row.status !== 'failed'"
        v-tooltip.top="methodTooltip(source)"
        class="method"
      >
        {{ methodLabel(source) }}
      </span>
    </div>
    <div v-if="problem" class="row-flex">
      <span class="sm t2">{{ problem }}</span>
      <span class="spacer" />
      <Button
        v-if="row.status === 'failed' && !viewOnly && isRetryable(row.failure_kind)"
        label="Retry"
        size="small"
        severity="secondary"
        variant="outlined"
        :loading="busy"
        @click.stop="retry"
      />
    </div>
  </article>
</template>

<style scoped>
.result {
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  cursor: pointer;
  transition: border-color 150ms;
}
.result:hover {
  border-color: var(--line-2);
}
.result-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 28px;
}
.result-title {
  font-size: 14px;
  font-weight: 500;
}
.method {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: 6px;
  font-size: 12px;
  color: var(--text-2);
}
</style>
