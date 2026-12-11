<!-- Documents panel: upload drop zone (own drop zone, see docs/frontend-spikes.md) and the document → analysis tree (decisions 5–7, 11). -->
<script setup lang="ts">
import Button from 'primevue/button'
import Menu from 'primevue/menu'
import Message from 'primevue/message'
import ProgressBar from 'primevue/progressbar'
import { computed, ref } from 'vue'

import type { DocumentOut } from '@/api/types'
import { useWorkspaceContext } from '@/composables/workspaceContext'
import { useLabels } from '@/composables/useLabels'
import { dependantsOfDocument } from '@/lib/cascade'
import { MAX_UPLOAD_MB, UPLOAD_ACCEPT } from '@/lib/constants'
import { formatNumber } from '@/lib/format'
import { REFERENCES_RULE } from '@/lib/messages'
import { useProvidersStore } from '@/stores/providers'
import { useWorkspaceStore } from '@/stores/workspace'

import AnalysisRow from './AnalysisRow.vue'
import JobRow from './JobRow.vue'

const ws = useWorkspaceStore()
const providers = useProvidersStore()
const labels = useLabels()
const context = useWorkspaceContext()

const fileInput = ref<HTMLInputElement | null>(null)
const dragging = ref(false)
const collapsed = ref(new Set<string>())
const menu = ref<InstanceType<typeof Menu> | null>(null)
const menuDoc = ref<DocumentOut | null>(null)

const builtinMax = computed(() => providers.builtinMaxWords())

const menuItems = [
  {
    label: 'Analyse',
    icon: 'pi pi-play',
    command: () => menuDoc.value && context.openAnalyse(menuDoc.value),
  },
  {
    label: 'Delete',
    icon: 'pi pi-trash',
    class: 'danger-item',
    command: () => menuDoc.value && confirmDeleteDocument(menuDoc.value),
  },
]

function toggle(id: string): void {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
}

function openMenu(event: Event, doc: DocumentOut): void {
  menuDoc.value = doc
  menu.value?.toggle(event)
}

function icon(doc: DocumentOut): string {
  if (doc.source_type === 'pdf') return 'pi pi-file-pdf'
  if (doc.source_type === 'docx') return 'pi pi-file-word'
  return 'pi pi-file'
}

function overLimit(doc: DocumentOut): boolean {
  return builtinMax.value !== null && doc.word_count !== null && doc.word_count > builtinMax.value
}

async function onPicked(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  await ws.uploadFiles(files)
}

async function onDrop(event: DragEvent): Promise<void> {
  dragging.value = false
  await ws.uploadFiles(Array.from(event.dataTransfer?.files ?? []))
}

function confirmDeleteDocument(doc: DocumentOut): void {
  const dependants = dependantsOfDocument(doc.id, ws.analyses, ws.comparisons, ws.syntheses)
  context.confirmDelete({
    title: 'Delete this document?',
    intro: `${doc.original_filename} and its stored text.`,
    dependants: dependants.map(labels.dependantLine),
    subject: doc.original_filename,
    action: () => ws.deleteDocument(doc.id),
  })
}
</script>

<template>
  <aside class="card documents">
    <div class="row-flex">
      <h2 class="h2">Documents</h2>
      <span class="meta num">{{ ws.documents.length }}</span>
    </div>

    <button
      type="button"
      class="drop-target"
      :class="{ dragging }"
      @click="fileInput?.click()"
      @dragenter.prevent="dragging = true"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
    >
      <i class="pi pi-upload" />
      <span class="strong sm">Drop PDF, DOCX or TXT</span>
      <span class="meta">Max {{ MAX_UPLOAD_MB }} MB · {{ REFERENCES_RULE }}</span>
    </button>
    <input ref="fileInput" type="file" :accept="UPLOAD_ACCEPT" multiple hidden @change="onPicked" />

    <div v-for="u in ws.uploads" :key="u.key" class="upload">
      <div class="row-flex sm">
        <i class="pi pi-file" />
        <span class="clamp-1">{{ u.name }}</span>
        <span class="spacer" />
        <Button
          v-if="u.error"
          icon="pi pi-times"
          text
          rounded
          size="small"
          severity="secondary"
          aria-label="Dismiss"
          @click="ws.dismissUpload(u.key)"
        />
      </div>
      <Message v-if="u.error" severity="error" size="small">{{ u.error }}</Message>
      <ProgressBar v-else :value="Math.round(u.progress * 100)" :show-value="false" class="bar" />
    </div>

    <p v-if="ws.documents.length === 0 && ws.uploads.length === 0" class="meta">
      No documents yet. Upload one to start.
    </p>

    <div class="tree" role="tree" aria-label="Documents and their analyses">
      <div v-for="doc in ws.documents" :key="doc.id" class="group" role="treeitem">
        <div class="row doc">
          <button
            type="button"
            class="doc-toggle"
            :aria-expanded="!collapsed.has(doc.id)"
            @click="toggle(doc.id)"
          >
            <i
              :class="collapsed.has(doc.id) ? 'pi pi-chevron-right' : 'pi pi-chevron-down'"
              class="chev"
            />
            <i :class="icon(doc)" />
            <span class="clamp-1 name" :title="doc.original_filename">{{
              doc.original_filename
            }}</span>
          </button>
          <span v-if="doc.word_count !== null" class="meta num">
            {{ formatNumber(doc.word_count) }} words
          </span>
          <Button
            icon="pi pi-ellipsis-v"
            text
            rounded
            size="small"
            severity="secondary"
            :aria-label="`Actions for ${doc.original_filename}`"
            @click="openMenu($event, doc)"
          />
        </div>
        <div
          v-if="overLimit(doc)"
          v-tooltip.right="
            `AITY Built-in reads about ${formatNumber(builtinMax!)} words; the rest is left out.`
          "
          class="limit meta"
        >
          <i class="pi pi-exclamation-triangle" /> Over the Built-in limit
        </div>
        <template v-if="!collapsed.has(doc.id)">
          <AnalysisRow v-for="a in ws.analysesOf(doc.id)" :key="a.analysis_id" :analysis="a" />
          <JobRow v-for="j in ws.analysisJobsOf(doc.id)" :key="j.id" :job="j" />
          <p
            v-if="ws.analysesOf(doc.id).length === 0 && ws.analysisJobsOf(doc.id).length === 0"
            class="meta none"
          >
            Not analysed yet
          </p>
        </template>
      </div>
    </div>

    <Menu ref="menu" :model="menuItems" popup />
  </aside>
</template>

<style scoped>
.documents {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.drop-target {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 16px;
  border: 1px dashed var(--line-2);
  border-radius: 8px;
  background: var(--sunk);
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.drop-target:hover,
.drop-target.dragging {
  background: var(--raised);
  border-color: var(--text-2);
}
.upload {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.bar {
  height: 4px;
}
.tree {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 36px;
  padding: 0 4px 0 8px;
  border-radius: 8px;
  font-size: 13px;
}
.row.doc {
  background: var(--raised);
  font-weight: 500;
}
.doc-toggle {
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
.doc-toggle .pi {
  color: var(--text-2);
}
.chev {
  font-size: 10px;
}
.name {
  min-width: 0;
}
.limit {
  padding-left: 32px;
  display: flex;
  align-items: center;
  gap: 4px;
  color: #7a4d00;
}
.none {
  padding: 4px 0 4px 32px;
}
</style>
