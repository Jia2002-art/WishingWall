import { defineStore } from 'pinia'
import { ref } from 'vue'

import { authApi } from '../api/auth'
import type { User } from '../types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const ready = ref(false)

  async function restore(): Promise<void> {
    try {
      const { user: current } = await authApi.me()
      user.value = current
    } catch {
      user.value = null
    } finally {
      ready.value = true
    }
  }

  async function login(username: string, password: string, remember: boolean): Promise<User> {
    const { user: loggedIn } = await authApi.login(username, password, remember)
    user.value = loggedIn
    return loggedIn
  }

  async function register(username: string, password: string): Promise<User> {
    const { user: created } = await authApi.register(username, password)
    user.value = created
    return created
  }

  async function logout(): Promise<void> {
    try {
      await authApi.logout()
    } finally {
      user.value = null
    }
  }

  return { user, ready, restore, login, register, logout }
})
