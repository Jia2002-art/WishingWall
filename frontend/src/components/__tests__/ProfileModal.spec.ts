import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthStore } from '../../stores/auth'
import { useToastStore } from '../../stores/toast'
import type { User } from '../../types'
import ProfileModal from '../ProfileModal.vue'

function makeUser(overrides: Partial<User> = {}): User {
  return {
    id: 1,
    username: 'zhaoxin',
    nickname: '赵欣',
    avatarType: 'letter',
    avatarValue: '0',
    avatarUrl: null,
    ...overrides,
  }
}

describe('ProfileModal', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('saves a trimmed nickname once changed', async () => {
    const auth = useAuthStore()
    auth.setUser(makeUser())
    const update = vi.spyOn(auth, 'updateNickname').mockImplementation(async (name) => {
      const next = { ...(auth.user as User), nickname: name }
      auth.setUser(next)
      return next
    })
    const wrapper = mount(ProfileModal)
    const input = wrapper.find('#profile-nickname')
    expect((input.element as HTMLInputElement).value).toBe('赵欣')
    expect(wrapper.find('.btn-primary').attributes('disabled')).toBeDefined()

    await input.setValue('  新昵称  ')
    expect(wrapper.find('.btn-primary').attributes('disabled')).toBeUndefined()
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(update).toHaveBeenCalledWith('新昵称')
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(useToastStore().items.at(-1)?.message).toBe('资料已更新')
    wrapper.unmount()
  })

  it('rejects wrong file types and oversized images, then uploads a valid one', async () => {
    const auth = useAuthStore()
    auth.setUser(makeUser())
    const upload = vi.spyOn(auth, 'uploadAvatar').mockImplementation(async () => {
      const next = {
        ...(auth.user as User),
        avatarType: 'image',
        avatarValue: 'new.png',
        avatarUrl: '/api/static/uploads/avatars/new.png',
      }
      auth.setUser(next)
      return next
    })
    const toast = useToastStore()
    const wrapper = mount(ProfileModal)
    const input = wrapper.find('input[type=file]')
    const choose = async (file: File) => {
      Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
      await input.trigger('change')
    }

    await choose(new File(['x'], 'bad.svg', { type: 'image/svg+xml' }))
    expect(toast.items.at(-1)?.message).toContain('仅支持')
    expect(wrapper.find('.btn-primary').attributes('disabled')).toBeDefined()

    const big = new File([new Uint8Array(2 * 1024 * 1024 + 1)], 'big.png', { type: 'image/png' })
    await choose(big)
    expect(toast.items.at(-1)?.message).toContain('2MB')
    expect(wrapper.find('.btn-primary').attributes('disabled')).toBeDefined()

    const png = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'a.png', { type: 'image/png' })
    await choose(png)
    expect(wrapper.find('.btn-primary').attributes('disabled')).toBeUndefined()
    await wrapper.find('form').trigger('submit')
    await flushPromises()

    expect(upload).toHaveBeenCalledWith(png)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('resets an uploaded avatar back to the default letter avatar', async () => {
    const auth = useAuthStore()
    auth.setUser(
      makeUser({
        avatarType: 'image',
        avatarValue: 'old.png',
        avatarUrl: '/api/static/uploads/avatars/old.png',
      }),
    )
    const reset = vi.spyOn(auth, 'resetAvatar').mockImplementation(async () => {
      const next = { ...(auth.user as User), avatarType: 'letter', avatarValue: '0', avatarUrl: null }
      auth.setUser(next)
      return next
    })
    const wrapper = mount(ProfileModal)
    expect(wrapper.find('.reset-link').exists()).toBe(true)
    await wrapper.find('.reset-link').trigger('click')
    await flushPromises()

    expect(reset).toHaveBeenCalledTimes(1)
    expect(wrapper.find('.reset-link').exists()).toBe(false)
    expect(useToastStore().items.at(-1)?.message).toBe('已恢复默认头像')
    wrapper.unmount()
  })
})
