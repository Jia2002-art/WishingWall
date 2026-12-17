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

  async function register(username: string, password: string, nickname?: string): Promise<User> {
    const { user: created } = await authApi.register(username, password, nickname)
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

  function setUser(next: User | null): void {
    user.value = next
  }

  async function updateNickname(nickname: string): Promise<User> {
    const { user: updated } = await authApi.updateProfile(nickname)
    user.value = updated
    return updated
  }

  async function uploadAvatar(file: File): Promise<User> {
    const { user: updated } = await authApi.uploadAvatar(file)
    user.value = updated
    return updated
  }

  async function resetAvatar(): Promise<User> {
    const { user: updated } = await authApi.resetAvatar()
    user.value = updated
    return updated
  }

  return {
    user,
    ready,
    restore,
    login,
    register,
    logout,
    setUser,
    updateNickname,
    uploadAvatar,
    resetAvatar,
  }
})
