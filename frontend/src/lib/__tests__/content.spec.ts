import { describe, expect, it } from 'vitest'

import {
  countChars,
  emotionLabel,
  letterAvatarChar,
  letterAvatarColor,
  tapeColorFor,
} from '../content'
import { formatDateTime } from '../format'

describe('countChars', () => {
  it('counts non-whitespace characters only', () => {
    expect(countChars(' 你 好\n世 界 ')).toBe(4)
    expect(countChars('')).toBe(0)
    expect(countChars(' \n\t ')).toBe(0)
    expect(countChars('abc def')).toBe(6)
    expect(countChars('字'.repeat(500))).toBe(500)
  })
})

describe('tapeColorFor', () => {
  it('is deterministic and stays inside the prototype palette', () => {
    const palette = ['#ffc88c', '#a8f7ef', '#9ed0ff', '#ffe387', '#feadff']
    const first = tapeColorFor('seed-card-01')
    expect(tapeColorFor('seed-card-01')).toBe(first)
    for (let i = 0; i < 40; i += 1) {
      expect(palette).toContain(tapeColorFor(`card-${i}`))
    }
    expect(new Set(Array.from({ length: 30 }, (_, i) => tapeColorFor(`card-${i}`))).size).toBeGreaterThan(1)
  })
})

describe('letter avatars', () => {
  it('maps avatarValue modulo six to a stable color', () => {
    expect(letterAvatarColor('0')).toBe('#ffd45e')
    expect(letterAvatarColor('1')).toBe('#69b1ff')
    expect(letterAvatarColor('2')).toBe('#c3abff')
    expect(letterAvatarColor('7')).toBe(letterAvatarColor('1'))
    expect(letterAvatarColor('oops')).toBe('#ffd45e')
  })

  it('takes the first character of the nickname, uppercased', () => {
    expect(letterAvatarChar('z')).toBe('Z')
    expect(letterAvatarChar('刘')).toBe('刘')
    expect(letterAvatarChar('  ')).toBe('?')
  })
})

describe('emotion labels', () => {
  it('maps the three labels', () => {
    expect(emotionLabel('positive')).toBe('正面')
    expect(emotionLabel('neutral')).toBe('中性')
    expect(emotionLabel('negative')).toBe('负面')
  })
})

describe('formatDateTime', () => {
  it('formats ISO timestamps in local time', () => {
    const local = new Date(2026, 3, 20, 15, 23, 32)
    expect(formatDateTime(local.toISOString())).toBe('2026-04-20 15:23:32')
  })

  it('returns an empty string for empty or invalid input', () => {
    expect(formatDateTime(null)).toBe('')
    expect(formatDateTime('')).toBe('')
    expect(formatDateTime('not-a-date')).toBe('')
  })
})
