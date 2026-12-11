<!-- Root: the routed page plus the one Toast outlet that store notices go to. -->
<script setup lang="ts">
import Toast from 'primevue/toast'
import { useToast } from 'primevue/usetoast'
import { onBeforeUnmount } from 'vue'

import { setNotifyListener } from '@/lib/notify'

const toast = useToast()
setNotifyListener((notice) =>
  toast.add({ ...notice, life: notice.severity === 'error' ? 8000 : 4000 }),
)
onBeforeUnmount(() => setNotifyListener(null))
</script>

<template>
  <RouterView />
  <Toast position="bottom-right" />
</template>
