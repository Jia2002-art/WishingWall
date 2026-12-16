import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { computeEmotionShares } from '../../lib/emotion'
import type { Emotion } from '../../types'
import EmotionRatioBar from '../EmotionRatioBar.vue'

const cards = (counts: Partial<Record<Emotion, number>>) => {
  const list: Array<{ emotion: Emotion }> = []
  for (const emotion of ['positive', 'neutral', 'negative'] as Emotion[]) {
    for (let i = 0; i < (counts[emotion] ?? 0); i += 1) list.push({ emotion })
  }
  return list
}

describe('EmotionRatioBar', () => {
  it('renders three coloured segments with labels and percentages', () => {
    const shares = computeEmotionShares(cards({ positive: 4, neutral: 4, negative: 2 }))
    const wrapper = mount(EmotionRatioBar, { props: { shares } })
    const segments = wrapper.findAll('.bar-seg')
    expect(segments).toHaveLength(3)
    expect(segments.map((s) => s.attributes('data-emotion'))).toEqual([
      'positive',
      'neutral',
      'negative',
    ])
    expect(segments.map((s) => s.attributes('style'))).toEqual([
      expect.stringContaining('width: 40%'),
      expect.stringContaining('width: 40%'),
      expect.stringContaining('width: 20%'),
    ])
    expect(wrapper.text()).toContain('正面 40%')
    expect(wrapper.text()).toContain('中性 40%')
    expect(wrapper.text()).toContain('负面 20%')
    expect(segments[0]!.attributes('title')).toBe('正面 40%（4 条）')
  })

  it('hides the text label on segments that are too narrow but keeps the tooltip', () => {
    const shares = computeEmotionShares(cards({ positive: 49, negative: 1 }))
    const wrapper = mount(EmotionRatioBar, { props: { shares } })
    const segments = wrapper.findAll('.bar-seg')
    expect(segments[0]!.find('.bar-label').exists()).toBe(true)
    expect(segments[1]!.find('.bar-label').exists()).toBe(false)
    expect(segments[1]!.attributes('title')).toBe('负面 2%（1 条）')
    expect(segments[1]!.attributes('style')).toContain('width: 2%')
  })

  it('omits zero-share segments', () => {
    const shares = computeEmotionShares(cards({ neutral: 3 }))
    const wrapper = mount(EmotionRatioBar, { props: { shares } })
    const segments = wrapper.findAll('.bar-seg')
    expect(segments).toHaveLength(1)
    expect(segments[0]!.attributes('data-emotion')).toBe('neutral')
    expect(wrapper.text()).toContain('中性 100%')
  })

  it('shows the grey empty state when there are no cards', () => {
    const shares = computeEmotionShares([])
    const wrapper = mount(EmotionRatioBar, { props: { shares } })
    expect(wrapper.find('.bar-empty').text()).toBe('暂无反馈')
    expect(wrapper.findAll('.bar-seg')).toHaveLength(0)
    expect(wrapper.find('.emotion-bar').classes()).toContain('empty')
  })
})
