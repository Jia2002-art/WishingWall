import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

import ToastHost from '../ToastHost.vue'
import { useToastStore } from '../../stores/toast'

describe('ToastHost', () => {
  it('announces errors as alerts and other toasts as status', () => {
    setActivePinia(createPinia())
    const toast = useToastStore()
    toast.push('error', '出错了')
    toast.push('success', '搞定了')
    const wrapper = mount(ToastHost)
    const toasts = wrapper.findAll('.toast')
    expect(toasts).toHaveLength(2)
    expect(toasts[0].attributes('role')).toBe('alert')
    expect(toasts[0].attributes('aria-atomic')).toBe('true')
    expect(toasts[1].attributes('role')).toBe('status')
  })
})
