<!-- Top bar on every logged-in page: app name, breadcrumbs, API keys link, avatar menu with Logout. -->
<script setup lang="ts">
import Menu from 'primevue/menu'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'

import { clearUserState } from '@/router'
import { useAuthStore } from '@/stores/auth'

defineProps<{
  /** Current session name, shown after "Sessions /" in the breadcrumbs. */
  sessionName?: string
  /** Current page name when it is not a session ("API keys"). */
  pageName?: string
}>()

const auth = useAuthStore()
const router = useRouter()
const menu = ref<InstanceType<typeof Menu> | null>(null)

const initials = computed(() => (auth.user?.username ?? '?').slice(0, 2).toUpperCase())
const items = computed(() => [
  { label: auth.user?.username ?? '', disabled: true },
  { separator: true },
  { label: 'Log out', icon: 'pi pi-sign-out', command: logout },
])

async function logout(): Promise<void> {
  try {
    await auth.logout()
  } finally {
    clearUserState()
    await router.push({ name: 'login' })
  }
}
</script>

<template>
  <header class="app-header">
    <RouterLink :to="{ name: 'home' }" class="logo">AITY</RouterLink>
    <nav class="crumbs" aria-label="Breadcrumbs">
      <RouterLink :to="{ name: 'home' }">Sessions</RouterLink>
      <template v-if="sessionName">
        <span class="sep">/</span><span class="current clamp-1">{{ sessionName }}</span>
      </template>
      <template v-else-if="pageName">
        <span class="sep">/</span><span class="current">{{ pageName }}</span>
      </template>
    </nav>
    <span class="spacer" />
    <RouterLink :to="{ name: 'apikeys' }" class="sm">API keys</RouterLink>
    <button
      type="button"
      class="avatar"
      aria-haspopup="true"
      aria-label="Account menu"
      @click="menu?.toggle($event)"
    >
      {{ initials }}
    </button>
    <Menu ref="menu" :model="items" popup />
  </header>
</template>

<style scoped>
.app-header {
  display: flex;
  align-items: center;
  gap: 16px;
  height: 60px;
  padding: 0 24px;
  border-bottom: 1px solid var(--line);
}
.logo {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
  text-decoration: none;
}
.crumbs {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
  color: var(--text-2);
}
.crumbs a {
  color: var(--text-2);
  text-decoration: none;
}
.crumbs a:hover {
  color: var(--text);
}
.sep {
  color: var(--text-3);
}
.current {
  max-width: 480px;
}
.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid var(--line-2);
  background: var(--bg);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.avatar:hover {
  background: var(--raised);
}
</style>
