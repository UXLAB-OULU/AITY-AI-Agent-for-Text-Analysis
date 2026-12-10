<!-- Centre of the workspace: top bar, lost-job messages, tabs and result cards (decision 10). -->
<script setup lang="ts">
import Button from 'primevue/button'
import Message from 'primevue/message'
import Tab from 'primevue/tab'
import TabList from 'primevue/tablist'
import Tabs from 'primevue/tabs'
import { computed } from 'vue'

import type { JobKind } from '@/api/types'
import { type ResultTab, useWorkspaceContext } from '@/composables/workspaceContext'
import { errorText, JOB_LOST } from '@/lib/messages'
import { notify } from '@/lib/notify'
import { type ResultItem, resultId } from '@/lib/results'
import { useWorkspaceStore } from '@/stores/workspace'

import ActionBar from './ActionBar.vue'
import JobCard from './JobCard.vue'
import ResultCard from './ResultCard.vue'

const ws = useWorkspaceStore()
const context = useWorkspaceContext()

const TAB_KIND: Record<ResultTab, JobKind | null> = {
  all: null,
  analyses: 'analysis',
  comparisons: 'comparison',
  syntheses: 'synthesis',
}

const items = computed<ResultItem[]>(() =>
  [
    ...ws.analyses.map((row) => ({ kind: 'analysis' as const, row, at: row.created_at })),
    ...ws.comparisons.map((row) => ({ kind: 'comparison' as const, row, at: row.created_at })),
    ...ws.syntheses.map((row) => ({ kind: 'synthesis' as const, row, at: row.created_at })),
  ].sort((a, b) => b.at.localeCompare(a.at)),
)

const tabs = computed(() => [
  { value: 'all' as const, label: 'All', count: items.value.length },
  { value: 'analyses' as const, label: 'Analyses', count: ws.analyses.length },
  { value: 'comparisons' as const, label: 'Comparisons', count: ws.comparisons.length },
  { value: 'syntheses' as const, label: 'Syntheses', count: ws.syntheses.length },
])

const kind = computed(() => TAB_KIND[context.tab.value])
const shownItems = computed(() =>
  kind.value ? items.value.filter((i) => i.kind === kind.value) : items.value,
)
/** Running jobs first, then queued ones by queue position. */
const shownJobs = computed(() =>
  ws.jobs
    .filter((j) => !kind.value || j.kind === kind.value)
    .sort((a, b) =>
      a.status === b.status
        ? (a.queue_position ?? 0) - (b.queue_position ?? 0)
        : a.status === 'running'
          ? -1
          : 1,
    ),
)

async function rerun(index: number): Promise<void> {
  const lost = ws.lostJobs[index]
  if (!lost) return
  try {
    await ws.rerun(lost)
  } catch (e) {
    notify({ severity: 'error', summary: "Couldn't run it again", detail: errorText(e) })
  }
}
</script>

<template>
  <ActionBar />

  <Message
    v-for="(lost, i) in ws.lostJobs"
    :key="lost.job.id"
    severity="warn"
    closable
    @close="ws.dismissLost(lost.job.id)"
  >
    <div class="row-flex">
      <span>{{
        lost.code === 'job_lost'
          ? JOB_LOST
          : "This job is no longer known to the server. Your results were reloaded; run it again if it's missing."
      }}</span>
      <Button
        label="Run again"
        size="small"
        severity="secondary"
        variant="outlined"
        @click="rerun(i)"
      />
    </div>
  </Message>

  <Tabs v-model:value="context.tab.value">
    <TabList>
      <Tab v-for="t in tabs" :key="t.value" :value="t.value">
        {{ t.label }} <span class="count">{{ t.count }}</span>
      </Tab>
    </TabList>
  </Tabs>

  <div class="list">
    <JobCard v-for="job in shownJobs" :key="job.id" :job="job" />
    <ResultCard v-for="item in shownItems" :key="resultId(item)" :item="item" />
    <div v-if="shownItems.length === 0 && shownJobs.length === 0" class="card sunk empty">
      <template v-if="context.tab.value === 'comparisons' || context.tab.value === 'syntheses'">
        Tick ok analyses in the documents panel, then Compare (2) or Synthesise (2–5).
      </template>
      <template v-else>Nothing here yet. Open a document's ⋮ menu and choose Analyse.</template>
    </div>
  </div>
</template>

<style scoped>
.count {
  margin-left: 4px;
  color: var(--text-3);
  font-weight: 400;
  font-variant-numeric: tabular-nums;
}
.list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.empty {
  padding: 24px;
  font-size: 13px;
  color: var(--text-2);
}
</style>
