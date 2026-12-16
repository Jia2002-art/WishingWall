import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import WallToolbar from '../WallToolbar.vue'

function mountToolbar(props: Record<string, unknown> = {}) {
  return mount(WallToolbar, {
    props: { tool: 'select', showBubble: false, organized: false, ...props },
  })
}

describe('WallToolbar', () => {
  it('renders the organize pill button with the default label', async () => {
    const wrapper = mountToolbar()
    const button = wrapper.find('.organize-btn')
    expect(button.exists()).toBe(true)
    expect(button.text()).toBe('智能整理')
    expect(button.classes()).not.toContain('active')
    expect(button.attributes('aria-pressed')).toBe('false')
    await button.trigger('click')
    expect(wrapper.emitted('organize')).toHaveLength(1)
  })

  it('switches to the selected "restore layout" state when organized', async () => {
    const wrapper = mountToolbar({ organized: true })
    const button = wrapper.find('.organize-btn')
    expect(button.text()).toBe('恢复布局')
    expect(button.classes()).toContain('active')
    expect(button.attributes('aria-pressed')).toBe('true')
    await button.trigger('click')
    expect(wrapper.emitted('organize')).toHaveLength(1)
  })

  it('keeps the three tool buttons and the add bubble behaviour', async () => {
    const wrapper = mountToolbar({ tool: 'add', showBubble: true })
    expect(wrapper.find('.add-bubble').text()).toContain('发表建议')
    const buttons = wrapper.findAll('.tool-btn')
    expect(buttons).toHaveLength(3)
    expect(buttons[0]!.classes()).toContain('active')
    await buttons[2]!.trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['hand'])
  })
})
