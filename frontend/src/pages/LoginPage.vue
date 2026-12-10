<!-- Log in / Create account (no email, no password reset in v1); API errors shown inline. -->
<script setup lang="ts">
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Message from 'primevue/message'
import Password from 'primevue/password'
import Tab from 'primevue/tab'
import TabList from 'primevue/tablist'
import Tabs from 'primevue/tabs'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/client'
import {
  accountErrorTarget,
  type AccountMode,
  INVITE_CODE_MAX,
  PASSWORD_MAX,
  validateAccount,
} from '@/lib/accountForm'
import { errorText } from '@/lib/messages'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const mode = ref<AccountMode>('login')
const username = ref('')
const password = ref('')
const inviteCode = ref('')
const busy = ref(false)
const formError = ref<string | null>(null)
const usernameError = ref<string | null>(null)
const passwordError = ref<string | null>(null)
const inviteCodeError = ref<string | null>(null)

function clearErrors(): void {
  formError.value = usernameError.value = passwordError.value = inviteCodeError.value = null
}

watch(mode, clearErrors)

const submitLabel = computed(() => (mode.value === 'login' ? 'Log in' : 'Create account'))

function validate(): boolean {
  const errors = validateAccount(mode.value, {
    username: username.value,
    password: password.value,
    inviteCode: inviteCode.value,
  })
  usernameError.value = errors.username ?? null
  passwordError.value = errors.password ?? null
  return !errors.username && !errors.password
}

async function submit(): Promise<void> {
  clearErrors()
  if (!validate()) return
  busy.value = true
  try {
    if (mode.value === 'login') await auth.login(username.value, password.value)
    else await auth.register(username.value, password.value, inviteCode.value.trim())
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.replace(redirect.startsWith('/') ? redirect : '/')
  } catch (error) {
    const target = error instanceof ApiError ? accountErrorTarget(error.code, error.message) : null
    if (target?.field === 'username') usernameError.value = target.text
    else if (target?.field === 'password') passwordError.value = target.text
    else if (target?.field === 'inviteCode') inviteCodeError.value = target.text
    else formError.value = target?.text ?? errorText(error)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login">
    <div class="card login-card">
      <div class="brand">
        <div class="h1">AITY</div>
        <div class="t2 sm">AI Agent for Text Analysis</div>
      </div>
      <Tabs v-model:value="mode">
        <TabList>
          <Tab value="login">Log in</Tab>
          <Tab value="register">Create account</Tab>
        </TabList>
      </Tabs>
      <form class="dialog-body" novalidate @submit.prevent="submit">
        <label class="field">
          Username
          <InputText
            v-model="username"
            autocomplete="username"
            :invalid="!!usernameError"
            maxlength="64"
            fluid
          />
          <span v-if="usernameError" class="help err">{{ usernameError }}</span>
          <span v-else-if="mode === 'register'" class="help">
            Letters and digits only. Case-sensitive.
          </span>
        </label>
        <label class="field">
          Password
          <Password
            v-model="password"
            :feedback="false"
            toggle-mask
            :invalid="!!passwordError"
            :input-props="{
              autocomplete: mode === 'login' ? 'current-password' : 'new-password',
              maxlength: PASSWORD_MAX,
            }"
            fluid
          />
          <span v-if="passwordError" class="help err">{{ passwordError }}</span>
          <span v-else-if="mode === 'register'" class="help">Use 8–100 characters.</span>
        </label>
        <label v-if="mode === 'register'" class="field">
          Invite code
          <InputText
            v-model="inviteCode"
            autocomplete="off"
            :invalid="!!inviteCodeError"
            :maxlength="INVITE_CODE_MAX"
            fluid
          />
          <span v-if="inviteCodeError" class="help err">{{ inviteCodeError }}</span>
          <span v-else class="help">From the person who invited you.</span>
        </label>
        <Message v-if="formError" severity="error" size="small">{{ formError }}</Message>
        <Button type="submit" :label="submitLabel" :loading="busy" fluid />
      </form>
    </div>
  </main>
</template>

<style scoped>
.login {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: var(--sunk);
}
.login-card {
  width: 400px;
  max-width: 100%;
  padding: 32px;
  display: flex;
  flex-direction: column;
  gap: 24px;
}
.brand {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>
