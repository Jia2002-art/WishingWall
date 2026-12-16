import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { Card } from '../../types'
import StickerCard from '../StickerCard.vue'

function makeCard(overrides: Partial<Card> = {}): Card {
  return {
    id: 'card-1',
    author: {
      id: 1,
      username: 'zhaoxin',
      nickname: '赵欣',
      avatarType: 'letter',
      avatarValue: '0',
      avatarUrl: null,
    },
    contentHtml: '<b>加粗</b>内容',
    contentText: '加粗内容',
    x: 500,
    y: 400,
    rotation: -1.5,
    emotion: 'positive',
    emotionScore: 0,
    createdAt: '2026-04-20T07:23:32Z',
    updatedAt: '2026-04-20T07:23:32Z',
    likeCount: 0,
    ...overrides,
  }
}

function mountCard(overrides: Partial<Card> = {}, props: Record<string, unknown> = {}) {
  return mount(StickerCard, {
    props: {
      card: makeCard(overrides),
      mine: false,
      selected: false,
      dragging: false,
      entering: false,
      liked: false,
      handMode: false,
      ...props,
    },
  })
}

describe('StickerCard', () => {
  it('renders sanitized content, author, time and position', () => {
    const wrapper = mountCard({ likeCount: 5, emotion: 'negative' }, { liked: true })
    expect(wrapper.find('.content').html()).toContain('<b>加粗</b>')
    expect(wrapper.find('.author-name').text()).toBe('赵欣')
    expect(wrapper.find('.author-time').text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
    expect(wrapper.find('.like-count').text()).toBe('5')
    expect(wrapper.classes()).toContain('emotion-negative')
    expect(wrapper.classes()).toContain('liked')
    expect(wrapper.attributes('style')).toContain('500px')
    expect(wrapper.attributes('style')).toContain('-1.5deg')
  })

  it('hides the like count when zero and emits like on others cards', async () => {
    const wrapper = mountCard({ likeCount: 0 })
    expect(wrapper.find('.like-count').exists()).toBe(false)
    const btn = wrapper.find('.like-btn')
    expect(btn.attributes('disabled')).toBeUndefined()
    await btn.trigger('click')
    expect(wrapper.emitted('like')?.[0]).toEqual(['card-1'])
  })

  it('disables liking on own cards and shows edit only when selected', async () => {
    const wrapper = mountCard({}, { mine: true, selected: true })
    const btn = wrapper.find('.like-btn')
    expect(btn.attributes('disabled')).toBeDefined()
    expect(btn.attributes('title')).toBe('不能给自己点赞')
    const edit = wrapper.find('.edit-btn')
    expect(edit.exists()).toBe(true)
    await edit.trigger('click')
    expect(wrapper.emitted('edit')?.[0]).toEqual(['card-1'])

    const unselected = mountCard({}, { mine: true, selected: false })
    expect(unselected.find('.edit-btn').exists()).toBe(false)
  })

  it('emits select, dblclick and pointerdown events', async () => {
    const wrapper = mountCard()
    await wrapper.trigger('click')
    await wrapper.trigger('dblclick')
    await wrapper.trigger('pointerdown', { button: 0, pointerId: 1 })
    expect(wrapper.emitted('select')?.[0]).toEqual(['card-1'])
    expect(wrapper.emitted('dblclick')?.[0]).toEqual(['card-1'])
    expect(wrapper.emitted('pointerdown')?.[0]?.[0]).toBe('card-1')
  })
})
