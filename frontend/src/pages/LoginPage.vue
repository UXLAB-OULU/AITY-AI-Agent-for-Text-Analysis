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
import { errorText } from '@/lib/messages'
import { useAuthStore } from '@/stores/auth'

const USERNAME = /^[A-Za-z0-9]+$/
const PASSWORD_MIN = 8
const PASSWORD_MAX = 100

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const mode = ref<'login' | 'register'>('login')
const username = ref('')
const password = ref('')
const busy = ref(false)
const formError = ref<string | null>(null)
const usernameError = ref<string | null>(null)
const passwordError = ref<string | null>(null)

watch(mode, () => {
  formError.value = usernameError.value = passwordError.value = null
})

const submitLabel = computed(() => (mode.value === 'login' ? 'Log in' : 'Create account'))

/** Register checks the rules before sending; login sends as typed (one answer for any mismatch). */
function validate(): boolean {
  usernameError.value = passwordError.value = null
  if (!username.value) usernameError.value = 'Enter a username.'
  else if (mode.value === 'register' && !USERNAME.test(username.value))
    usernameError.value = 'Letters and digits only.'
  if (!password.value) passwordError.value = 'Enter a password.'
  else if (
    mode.value === 'register' &&
    (password.value.length < PASSWORD_MIN || password.value.length > PASSWORD_MAX)
  )
    passwordError.value = `Use ${PASSWORD_MIN}–${PASSWORD_MAX} characters.`
  return !usernameError.value && !passwordError.value
}

async function submit(): Promise<void> {
  formError.value = null
  if (!validate()) return
  busy.value = true
  try {
    if (mode.value === 'login') await auth.login(username.value, password.value)
    else await auth.register(username.value, password.value)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/'
    await router.replace(redirect.startsWith('/') ? redirect : '/')
  } catch (error) {
    if (error instanceof ApiError && error.code === 'invalid_credentials')
      formError.value = 'Wrong username or password.'
    else if (error instanceof ApiError && error.code === 'username_taken')
      usernameError.value = 'That username is taken. Try another.'
    else if (error instanceof ApiError && error.code === 'invalid_username')
      usernameError.value = error.message
    else if (error instanceof ApiError && error.code === 'invalid_password')
      passwordError.value = error.message
    else formError.value = errorText(error)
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
