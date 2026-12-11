<!-- Head of an opened result: back to the list, title, status tag, Delete and the model/time line. -->
<script setup lang="ts">
import Button from 'primevue/button'

import type { ResultStatus } from '@/api/types'

import StatusTag from './StatusTag.vue'

defineProps<{ title: string; status: ResultStatus; meta: string }>()
defineEmits<{ delete: [] }>()
</script>

<template>
  <div class="result-header">
    <RouterLink :to="{ name: 'workspace' }" class="back">
      <i class="pi pi-arrow-left" /> Back to results
    </RouterLink>
    <div class="row-flex">
      <h2 class="h1 clamp-1 title">{{ title }}</h2>
      <StatusTag :status="status" />
      <span class="spacer" />
      <Button
        label="Delete"
        icon="pi pi-trash"
        severity="danger"
        variant="outlined"
        @click="$emit('delete')"
      />
    </div>
    <p class="sm t2">{{ meta }}</p>
  </div>
</template>

<style scoped>
.result-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  text-decoration: none;
  color: var(--text-2);
  width: fit-content;
}
.back:hover {
  color: var(--text);
}
.title {
  min-width: 0;
  font-size: 20px;
  line-height: 28px;
}
</style>
