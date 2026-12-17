import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import { useAuthStore } from '../../stores/auth'
import type { User } from '../../types'
import SidebarNav from '../SidebarNav.vue'

function makeUser(index: number): User {
  return {
    id: index,
    username: `user${index}`,
    nickname: `用户${index}`,
    avatarType: 'letter',
    avatarValue: String(index % 6),
    avatarUrl: null,
  }
}

describe('SidebarNav online members (AC-19)', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('shows every avatar when there are 8 or fewer members', () => {
    const wrapper = mount(SidebarNav, {
      props: { onlineUsers: Array.from({ length: 8 }, (_, i) => makeUser(i + 1)) },
    })
    expect(wrapper.findAll('.online-item')).toHaveLength(8)
    expect(wrapper.find('.online-more').exists()).toBe(false)
  })

  it('folds members beyond 8 into a +N button and lists everyone', async () => {
    const users = Array.from({ length: 10 }, (_, i) => makeUser(i + 1))
    const wrapper = mount(SidebarNav, { props: { onlineUsers: users } })

    expect(wrapper.findAll('.online-item')).toHaveLength(8)
    const more = wrapper.find('.online-more')
    expect(more.exists()).toBe(true)
    expect(more.text()).toBe('+2')
    expect(wrapper.find('.people-popover').exists()).toBe(false)

    await more.trigger('click')
    expect(wrapper.find('.people-popover').exists()).toBe(true)
    expect(wrapper.find('.popover-title').text()).toBe('在线成员 · 10')
    expect(wrapper.findAll('.people-row')).toHaveLength(10)
    expect(wrapper.find('.people-popover').text()).toContain('用户10')
  })

  it('never renders guests and asks guests to log in from the footer', async () => {
    const wrapper = mount(SidebarNav, { props: { onlineUsers: [] } })
    expect(wrapper.findAll('.online-item')).toHaveLength(0)
    expect(wrapper.find('.online-more').exists()).toBe(false)

    await wrapper.find('.footer-avatar').trigger('click')
    expect(wrapper.emitted('login')).toHaveLength(1)
    expect(wrapper.find('.account-popover').exists()).toBe(false)
  })

  it('shows the signed-in user in the footer and emits logout from the account menu', async () => {
    const auth = useAuthStore()
    auth.user = makeUser(1)
    const wrapper = mount(SidebarNav, { props: { onlineUsers: [auth.user] } })

    const footer = wrapper.find('.footer-avatar')
    expect(footer.attributes('aria-label')).toContain('用户1')
    await footer.trigger('click')

    expect(wrapper.find('.account-popover').exists()).toBe(true)
    expect(wrapper.find('.account-username').text()).toBe('@user1')
    await wrapper.find('.logout-btn').trigger('click')
    expect(wrapper.emitted('logout')).toHaveLength(1)
    expect(wrapper.find('.account-popover').exists()).toBe(false)
  })

  it('opens the profile editor from the account menu', async () => {
    const auth = useAuthStore()
    auth.user = makeUser(1)
    const wrapper = mount(SidebarNav, { props: { onlineUsers: [auth.user] } })

    await wrapper.find('.footer-avatar').trigger('click')
    await wrapper.find('.edit-profile-btn').trigger('click')
    expect(wrapper.emitted('editProfile')).toHaveLength(1)
    expect(wrapper.find('.account-popover').exists()).toBe(false)
  })
})
