// The logged-in user. The session cookie is HttpOnly: the app only asks /auth/me who it is.
import { defineStore } from 'pinia'
import { ref } from 'vue'

import { ApiError } from '@/api/client'
import { authApi } from '@/api/endpoints'
import type { UserOut } from '@/api/types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<UserOut | null>(null)
  /** True once /auth/me has answered (either way) since the page loaded. */
  const checked = ref(false)

  /** Ask the server who is logged in; a 401 just means nobody. */
  async function loadMe(): Promise<UserOut | null> {
    try {
      user.value = await authApi.me()
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error
      user.value = null
    } finally {
      checked.value = true
    }
    return user.value
  }

  async function login(username: string, password: string): Promise<void> {
    user.value = await authApi.login(username, password)
    checked.value = true
  }

  async function register(username: string, password: string, inviteCode = ''): Promise<void> {
    user.value = await authApi.register(username, password, inviteCode)
    checked.value = true
  }

  /** Log out on every device (the API revokes all tokens); local state is cleared either way. */
  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } finally {
      forget()
    }
  }

  /** Drop the user locally (after logout or a 401). */
  function forget(): void {
    user.value = null
    checked.value = true
  }

  return { user, checked, loadMe, login, register, logout, forget }
})
