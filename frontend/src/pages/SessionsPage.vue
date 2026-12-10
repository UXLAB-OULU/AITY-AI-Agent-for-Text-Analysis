<!-- Sessions home (NotebookLM-style): grid or list, search by name in the browser, newest first. -->
<script setup lang="ts">
import Button from 'primevue/button'
import DataView from 'primevue/dataview'
import IconField from 'primevue/iconfield'
import InputIcon from 'primevue/inputicon'
import InputText from 'primevue/inputtext'
import Menu from 'primevue/menu'
import Message from 'primevue/message'
import ProgressSpinner from 'primevue/progressspinner'
import SelectButton from 'primevue/selectbutton'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import type { SessionCreate, SessionOut } from '@/api/types'
import AppHeader from '@/components/AppHeader.vue'
import DeleteDialog from '@/components/DeleteDialog.vue'
import SessionDialog from '@/components/SessionDialog.vue'
import { formatDate, plural } from '@/lib/format'
import { errorText } from '@/lib/messages'
import { useSessionsStore } from '@/stores/sessions'

type Layout = 'grid' | 'list'
const LAYOUTS: { label: string; value: Layout }[] = [
  { label: 'Grid', value: 'grid' },
  { label: 'List', value: 'list' },
]

const store = useSessionsStore()
const router = useRouter()

const layout = ref<Layout>('grid')
const search = ref('')
const loadError = ref<string | null>(null)

const dialogOpen = ref(false)
const editing = ref<SessionOut | null>(null)
const deleting = ref<SessionOut | null>(null)
const deleteOpen = ref(false)
const menu = ref<InstanceType<typeof Menu> | null>(null)
const menuTarget = ref<SessionOut | null>(null)

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  return q ? store.items.filter((s) => s.name.toLowerCase().includes(q)) : store.items
})

const menuItems = [
  { label: 'Edit', icon: 'pi pi-pencil', command: () => openEdit(menuTarget.value) },
  {
    label: 'Delete',
    icon: 'pi pi-trash',
    class: 'danger-item',
    command: () => openDelete(menuTarget.value),
  },
]

onMounted(async () => {
  try {
    await store.load()
  } catch (e) {
    loadError.value = errorText(e)
  }
})

function open(session: SessionOut): void {
  void router.push({ name: 'workspace', params: { sid: session.id } })
}

function openMenu(event: Event, session: SessionOut): void {
  menuTarget.value = session
  menu.value?.toggle(event)
}

function openCreate(): void {
  editing.value = null
  dialogOpen.value = true
}

function openEdit(session: SessionOut | null): void {
  editing.value = session
  dialogOpen.value = true
}

function openDelete(session: SessionOut | null): void {
  deleting.value = session
  deleteOpen.value = !!session
}

async function save(body: SessionCreate): Promise<void> {
  if (editing.value) await store.update(editing.value.id, body)
  else open(await store.create(body))
}

const deleteIntro = computed(() =>
  deleting.value
    ? `“${deleting.value.name}” with its ${plural(deleting.value.document_count, 'document')} and every analysis, comparison and synthesis in it. This can't be undone.`
    : '',
)
</script>

<template>
  <div class="page">
    <AppHeader />
    <main class="page-body stack">
      <div class="toolbar">
        <h1 class="h1">Your sessions</h1>
        <span class="spacer" />
        <IconField v-if="store.items.length">
          <InputIcon class="pi pi-search" />
          <InputText v-model="search" placeholder="Search by name" aria-label="Search sessions" />
        </IconField>
        <SelectButton
          v-if="store.items.length"
          v-model="layout"
          :options="LAYOUTS"
          option-label="label"
          option-value="value"
          :allow-empty="false"
          aria-label="Layout"
        />
        <Button label="New session" icon="pi pi-plus" @click="openCreate" />
      </div>

      <Message v-if="loadError" severity="error">{{ loadError }}</Message>
      <div v-else-if="store.loading && !store.loaded" class="center">
        <ProgressSpinner style="width: 32px; height: 32px" />
      </div>

      <div v-else-if="store.loaded && store.items.length === 0" class="card sunk empty">
        <i class="pi pi-folder-open empty-icon" />
        <div class="h2">Create your first session</div>
        <p class="t2 sm">
          A session holds the documents you upload and everything you run on them.
        </p>
        <Button label="New session" icon="pi pi-plus" @click="openCreate" />
      </div>

      <DataView v-else-if="store.loaded" :value="filtered" :layout="layout" data-key="id">
        <template #empty>
          <p class="t2 sm">No session matches “{{ search }}”.</p>
        </template>
        <template #grid="{ items }">
          <div class="grid">
            <article
              v-for="s in items as SessionOut[]"
              :key="s.id"
              class="card session-card"
              tabindex="0"
              @click="open(s)"
              @keydown.enter="open(s)"
            >
              <div class="card-head">
                <h2 class="h2 clamp-2">{{ s.name }}</h2>
                <Button
                  icon="pi pi-ellipsis-v"
                  text
                  rounded
                  size="small"
                  severity="secondary"
                  aria-label="Session actions"
                  @click.stop="openMenu($event, s)"
                />
              </div>
              <p class="sm t2 clamp-2 description" :class="{ t3: !s.description }">
                {{ s.description || 'No description' }}
              </p>
              <span class="meta">
                Updated {{ formatDate(s.updated_at) }} · {{ plural(s.document_count, 'document') }}
              </span>
            </article>
          </div>
        </template>
        <template #list="{ items }">
          <div class="card list">
            <div
              v-for="s in items as SessionOut[]"
              :key="s.id"
              class="list-row"
              tabindex="0"
              @click="open(s)"
              @keydown.enter="open(s)"
            >
              <span class="strong clamp-1 name">{{ s.name }}</span>
              <span class="meta num">{{ plural(s.document_count, 'document') }}</span>
              <span class="meta num date">{{ formatDate(s.updated_at) }}</span>
              <Button
                icon="pi pi-ellipsis-v"
                text
                rounded
                size="small"
                severity="secondary"
                aria-label="Session actions"
                @click.stop="openMenu($event, s)"
              />
            </div>
          </div>
        </template>
      </DataView>
    </main>

    <Menu ref="menu" :model="menuItems" popup />
    <SessionDialog v-model:visible="dialogOpen" :session="editing" :save="save" />
    <DeleteDialog
      v-if="deleting"
      v-model:visible="deleteOpen"
      title="Delete this session?"
      :intro="deleteIntro"
      :subject="deleting.name"
      :action="() => store.remove(deleting!.id)"
    />
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.center {
  display: flex;
  justify-content: center;
  padding: 48px;
}
.empty {
  padding: 48px 24px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  text-align: center;
}
.empty-icon {
  font-size: 24px;
  color: var(--text-3);
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
}
.session-card {
  padding: 16px;
  min-height: 160px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  cursor: pointer;
  transition: border-color 150ms;
}
.session-card:hover {
  border-color: var(--line-2);
}
.card-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  justify-content: space-between;
}
.description {
  margin-bottom: auto;
}
.list {
  overflow: hidden;
}
.list-row {
  display: flex;
  align-items: center;
  gap: 16px;
  height: 48px;
  padding: 0 8px 0 16px;
  border-top: 1px solid var(--line);
  cursor: pointer;
}
.list-row:first-child {
  border-top: 0;
}
.list-row:hover {
  background: var(--sunk);
}
.name {
  flex: 1;
  min-width: 0;
}
.date {
  width: 96px;
  text-align: right;
}
</style>
