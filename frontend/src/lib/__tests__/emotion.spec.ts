import { describe, expect, it } from 'vitest'

import { estimateCardHeight } from '../canvas'
import {
  EMOTION_ORDER,
  ORGANIZE_CARD_GAP,
  ORGANIZE_TOP,
  columnCenterX,
  computeEmotionShares,
  organizeLayout,
} from '../emotion'
import type { Emotion } from '../../types'

const sample = (emotion: Emotion) => ({ emotion })

describe('computeEmotionShares (largest remainder)', () => {
  it('computes rounded percentages that always add up to 100', () => {
    const shares = computeEmotionShares([
      ...Array.from({ length: 4 }, () => sample('positive')),
      ...Array.from({ length: 4 }, () => sample('neutral')),
      ...Array.from({ length: 2 }, () => sample('negative')),
    ])
    expect(shares.total).toBe(10)
    expect(shares.percents).toEqual({ positive: 40, neutral: 40, negative: 20 })
  })

  it('distributes the remainder to the largest fractional parts', () => {
    const thirds = computeEmotionShares([sample('positive'), sample('neutral'), sample('negative')])
    // 33.33 / 33.33 / 33.33 -> tie resolved by EMOTION_ORDER (positive gets the extra).
    expect(thirds.percents).toEqual({ positive: 34, neutral: 33, negative: 33 })
    const two = computeEmotionShares([sample('positive'), sample('neutral'), sample('neutral')])
    expect(two.percents).toEqual({ positive: 33, neutral: 67, negative: 0 })
    const seven = computeEmotionShares([
      ...Array.from({ length: 7 }, () => sample('positive')),
      ...Array.from({ length: 3 }, () => sample('negative')),
    ])
    expect(seven.percents).toEqual({ positive: 70, neutral: 0, negative: 30 })
  })

  it('keeps the sum at 100 for every distribution (property check)', () => {
    for (let p = 0; p <= 7; p += 1) {
      for (let n = 0; n <= 7; n += 1) {
        for (let u = 0; u <= 7; u += 1) {
          const cards = [
            ...Array.from({ length: p }, () => sample('positive')),
            ...Array.from({ length: u }, () => sample('neutral')),
            ...Array.from({ length: n }, () => sample('negative')),
          ]
          const shares = computeEmotionShares(cards)
          const sum = EMOTION_ORDER.reduce((acc, key) => acc + shares.percents[key], 0)
          if (cards.length === 0) {
            expect(sum).toBe(0)
          } else {
            expect(sum).toBe(100)
            EMOTION_ORDER.forEach((key) => {
              const raw = (shares.counts[key] * 100) / cards.length
              // Largest remainder rounding is always floor or ceil of the exact value.
              expect(shares.percents[key]).toBeGreaterThanOrEqual(Math.floor(raw))
              expect(shares.percents[key]).toBeLessThanOrEqual(Math.ceil(raw))
            })
          }
        }
      }
    }
  })

  it('returns zeros for an empty wall', () => {
    const shares = computeEmotionShares([])
    expect(shares.total).toBe(0)
    expect(shares.counts).toEqual({ positive: 0, neutral: 0, negative: 0 })
    expect(shares.percents).toEqual({ positive: 0, neutral: 0, negative: 0 })
  })
})

describe('organizeLayout (smart organise derived view)', () => {
  const card = (id: string, emotion: Emotion, y: number, contentText = '短文本') => ({
    id,
    emotion,
    y,
    contentText,
  })

  it('centers the three 300px columns with 32px gaps inside the 1820px canvas', () => {
    // Total width 300*3 + 32*2 = 964 -> starts at (1820-964)/2 = 428.
    expect(columnCenterX('positive')).toBe(578)
    expect(columnCenterX('neutral')).toBe(910)
    expect(columnCenterX('negative')).toBe(1242)

    const slots = organizeLayout([
      card('p1', 'positive', 500),
      card('n1', 'neutral', 400),
      card('g1', 'negative', 300),
    ])
    expect(slots.get('p1')?.x).toBe(578)
    expect(slots.get('n1')?.x).toBe(910)
    expect(slots.get('g1')?.x).toBe(1242)
    expect(slots.get('p1')?.column).toBe('positive')
    expect(slots.get('n1')?.column).toBe('neutral')
    expect(slots.get('g1')?.column).toBe('negative')
  })

  it('sorts each column by original y ascending and stacks with a 24px gap, rotation 0', () => {
    const slots = organizeLayout([
      card('p-low', 'positive', 800, '第一行'),
      card('p-high', 'positive', 120, '第一行\n第二行'),
      card('p-mid', 'positive', 400, '短'),
    ])
    const high = slots.get('p-high')!
    const mid = slots.get('p-mid')!
    const low = slots.get('p-low')!

    expect(high.rotation).toBe(0)
    expect(mid.rotation).toBe(0)
    expect(low.rotation).toBe(0)
    expect(high.column).toBe('positive')

    const hHigh = estimateCardHeight('第一行\n第二行')
    const hMid = estimateCardHeight('短')
    const hLow = estimateCardHeight('第一行')
    expect(high.y).toBe(ORGANIZE_TOP + hHigh / 2)
    expect(mid.y).toBe(high.y + hHigh / 2 + ORGANIZE_CARD_GAP + hMid / 2)
    expect(low.y).toBe(mid.y + hMid / 2 + ORGANIZE_CARD_GAP + hLow / 2)
  })

  it('keeps input order for equal original y and never drops cards', () => {
    const slots = organizeLayout([
      card('a', 'negative', 300),
      card('b', 'negative', 300),
      card('c', 'negative', 100),
    ])
    expect([...slots.keys()].sort()).toEqual(['a', 'b', 'c'])
    expect(slots.get('c')!.y).toBeLessThan(slots.get('a')!.y)
    expect(slots.get('a')!.y).toBeLessThan(slots.get('b')!.y)
  })

  it('does not mutate the input cards and handles an empty wall', () => {
    const cards = [card('only', 'positive', 321)]
    const snapshot = JSON.parse(JSON.stringify(cards))
    const slots = organizeLayout(cards)
    expect(cards).toEqual(snapshot)
    expect(slots.size).toBe(1)
    expect(organizeLayout([]).size).toBe(0)
  })
})
