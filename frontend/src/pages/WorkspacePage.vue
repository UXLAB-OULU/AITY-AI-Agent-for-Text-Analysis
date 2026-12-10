<!-- Session workspace: documents panel on the left, results list or one result in the centre. -->
<script setup lang="ts">
import Button from 'primevue/button'
import Message from 'primevue/message'
import ProgressSpinner from 'primevue/progressspinner'
import { computed, onBeforeUnmount, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { sessionsApi } from '@/api/endpoints'
import type { DocumentOut, SessionCreate } from '@/api/types'
import AppHeader from '@/components/AppHeader.vue'
import DeleteDialog from '@/components/DeleteDialog.vue'
import SessionDialog from '@/components/SessionDialog.vue'
import AnalyseDialog from '@/components/workspace/AnalyseDialog.vue'
import DocumentsPanel from '@/components/workspace/DocumentsPanel.vue'
import MultiInputDialog from '@/components/workspace/MultiInputDialog.vue'
import { type DeleteRequest, type ResultTab, WORKSPACE_KEY } from '@/composables/workspaceContext'
import { errorText } from '@/lib/messages'
import { useApiKeysStore } from '@/stores/apikeys'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

const route = useRoute()
const router = useRouter()
const ws = useWorkspaceStore()
const providers = useProvidersStore()
const keys = useApiKeysStore()

const sid = computed(() => String(route.params.sid))

// Decision 9: ticks are one ref here; kept while switching tabs or opening results,
// cleared when the session changes and after a successful submit.
const ticked = ref<string[]>([])

function toggleTick(id: string): void {
  ticked.value = ticked.value.includes(id)
    ? ticked.value.filter((t) => t !== id)
    : [...ticked.value, id]
}

function clearTicks(): void {
  ticked.value = []
}

// A ticked analysis that is gone (deleted, cascade) or no longer ok drops out.
watch(
  () => ws.analyses,
  (rows) => {
    const ok = new Set(rows.filter((a) => a.status === 'ok').map((a) => a.analysis_id))
    if (ticked.value.some((id) => !ok.has(id)))
      ticked.value = ticked.value.filter((id) => ok.has(id))
  },
)

const tickedAnalyses = computed(() =>
  ticked.value.flatMap((id) => {
    const a = ws.analysesById.get(id)
    return a ? [a] : []
  }),
)

const analyseOpen = ref(false)
const analyseDoc = ref<DocumentOut | null>(null)
const multiOpen = ref(false)
const multiKind = ref<'comparison' | 'synthesis'>('comparison')
const deleteOpen = ref(false)
const deleteRequest = ref<DeleteRequest | null>(null)
const editOpen = ref(false)
const tab = ref<ResultTab>('all')

provide(WORKSPACE_KEY, {
  ticked,
  toggleTick,
  clearTicks,
  tab,
  openAnalyse: (doc) => {
    analyseDoc.value = doc
    analyseOpen.value = true
  },
  openCompare: () => {
    multiKind.value = 'comparison'
    multiOpen.value = true
  },
  openSynthesise: () => {
    multiKind.value = 'synthesis'
    multiOpen.value = true
  },
  confirmDelete: (request) => {
    deleteRequest.value = request
    deleteOpen.value = true
  },
})

watch(
  sid,
  async (id) => {
    clearTicks()
    tab.value = 'all'
    await ws.load(id)
  },
  { immediate: true },
)

void providers.ensureLoaded().catch(() => undefined)
void keys.load().catch(() => undefined)

onBeforeUnmount(() => ws.reset())

async function saveSession(body: SessionCreate): Promise<void> {
  await ws.updateSession(body)
}

function onSubmitted(): void {
  clearTicks()
  if (route.name !== 'workspace')
    void router.push({ name: 'workspace', params: { sid: sid.value } })
}

const exportHref = computed(() => sessionsApi.exportUrl(sid.value))
const loadErrorText = computed(() => (ws.loadError ? errorText(ws.loadError) : null))
</script>

<template>
  <div class="page">
    <AppHeader :session-name="ws.session?.name" />

    <main v-if="ws.loadError" class="page-body">
      <Message severity="error">
        {{
          ws.loadError.status === 404
            ? 'This session does not exist or was deleted.'
            : loadErrorText
        }}
      </Message>
      <RouterLink :to="{ name: 'home' }">Back to your sessions</RouterLink>
    </main>

    <div v-else-if="!ws.session" class="loading">
      <ProgressSpinner style="width: 32px; height: 32px" />
    </div>

    <template v-else>
      <section class="session-head">
        <div class="title">
          <h1 class="h1 clamp-1">{{ ws.session.name }}</h1>
          <p v-if="ws.session.description" class="t2 sm clamp-2">{{ ws.session.description }}</p>
        </div>
        <Button label="Edit" severity="secondary" variant="outlined" @click="editOpen = true" />
        <a :href="exportHref" class="p-button p-button-secondary p-button-outlined export" download>
          Export CSV
        </a>
      </section>

      <div class="workspace">
        <DocumentsPanel class="panel" />
        <section class="main">
          <RouterView />
        </section>
      </div>
    </template>

    <SessionDialog v-model:visible="editOpen" :session="ws.session" :save="saveSession" />
    <AnalyseDialog v-model:visible="analyseOpen" :document="analyseDoc" />
    <MultiInputDialog
      v-model:visible="multiOpen"
      :kind="multiKind"
      :inputs="tickedAnalyses"
      @submitted="onSubmitted"
    />
    <DeleteDialog
      v-if="deleteRequest"
      v-model:visible="deleteOpen"
      :title="deleteRequest.title"
      :intro="deleteRequest.intro"
      :dependants="deleteRequest.dependants"
      :subject="deleteRequest.subject"
      :action="deleteRequest.action"
    />
  </div>
</template>

<style scoped>
.loading {
  display: flex;
  justify-content: center;
  padding: 64px;
}
.session-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 24px 24px 16px;
}
.title {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.export {
  text-decoration: none;
  gap: 8px;
}
.workspace {
  display: flex;
  align-items: flex-start;
  gap: 24px;
  padding: 0 24px 24px;
}
.panel {
  flex: 0 0 336px;
}
.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
</style>
