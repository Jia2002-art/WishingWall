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
    expect(wrapper.classes()).toContain('selected')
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

  it('shows an emotion tag only when selected (and keeps the edit button for own cards)', () => {
    const selected = mountCard({ emotion: 'negative' }, { selected: true })
    expect(selected.find('.emotion-tag').text()).toBe('负面')
    const unselected = mountCard({ emotion: 'negative' }, { selected: false })
    expect(unselected.find('.emotion-tag').exists()).toBe(false)

    const mine = mountCard({ emotion: 'positive' }, { mine: true, selected: true })
    expect(mine.find('.emotion-tag').text()).toBe('正面')
    expect(mine.find('.edit-btn').exists()).toBe(true)
  })

  it('is keyboard focusable with a descriptive label and supports Enter/Space', async () => {
    const wrapper = mountCard({ contentText: '愿一切顺利' })
    expect(wrapper.attributes('tabindex')).toBe('0')
    expect(wrapper.attributes('role')).toBe('article')
    expect(wrapper.attributes('aria-label')).toContain('赵欣')
    expect(wrapper.attributes('aria-label')).toContain('愿一切顺利')
    expect(wrapper.attributes('aria-label')).not.toContain('已选中')
    await wrapper.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('select')?.[0]).toEqual(['card-1'])
    await wrapper.trigger('keydown', { key: ' ' })
    expect(wrapper.emitted('select')).toHaveLength(2)
    expect(wrapper.emitted('edit')).toBeUndefined()
  })

  it('edits own selected card with Enter and ignores keys bubbling from inner buttons', async () => {
    const mine = mountCard({}, { mine: true, selected: true })
    expect(mine.attributes('aria-label')).toContain('已选中')
    await mine.trigger('keydown', { key: 'Enter' })
    expect(mine.emitted('edit')?.[0]).toEqual(['card-1'])
    expect(mine.emitted('select')).toBeUndefined()

    // Enter/Space bubbling from the like button must not select the card.
    const other = mountCard()
    await other.find('.like-btn').trigger('keydown', { key: 'Enter' })
    await other.find('.like-btn').trigger('keydown', { key: ' ' })
    expect(other.emitted('select')).toBeUndefined()
    expect(other.emitted('edit')).toBeUndefined()
  })

  it('applies the derived layout override (x, y, rotation 0) when provided', () => {
    const wrapper = mountCard(
      { x: 500, y: 400, rotation: -2.5 },
      { layout: { x: 910, y: 321.5, rotation: 0, column: 'neutral' } },
    )
    const style = wrapper.attributes('style') ?? ''
    expect(style).toContain('910px')
    expect(style).toContain('321.5px')
    expect(style).toContain('rotate(0deg)')
    expect(style).not.toContain('500px')
    expect(style).not.toContain('-2.5deg')
  })
})
