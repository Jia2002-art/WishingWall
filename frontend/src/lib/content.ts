import type { Emotion } from '../types'

export const MAX_CONTENT_CHARS = 500

/** Length used for the 1-500 limit: characters excluding all whitespace. */
export function countChars(text: string): number {
  return text.replace(/\s+/g, '').length
}

export const EMOTION_LABELS: Record<Emotion, string> = {
  positive: '正面',
  neutral: '中性',
  negative: '负面',
}

export function emotionLabel(emotion: Emotion): string {
  return EMOTION_LABELS[emotion] ?? '中性'
}

const TAPE_COLORS = ['#ffc88c', '#a8f7ef', '#9ed0ff', '#ffe387', '#feadff']

/** Deterministic decorative tape color per card id (5 colors from the prototype). */
export function tapeColorFor(cardId: string): string {
  let hash = 0
  for (let i = 0; i < cardId.length; i += 1) {
    hash = (hash * 31 + cardId.charCodeAt(i)) >>> 0
  }
  return TAPE_COLORS[hash % TAPE_COLORS.length] ?? TAPE_COLORS[0]!
}

const LETTER_COLORS = ['#ffd45e', '#69b1ff', '#c3abff', '#4cd9c0', '#ff9f7a', '#f78fb3']

export function letterAvatarColor(avatarValue: string): string {
  const n = Number.parseInt(avatarValue, 10)
  const idx = Number.isFinite(n) ? Math.abs(n) % LETTER_COLORS.length : 0
  return LETTER_COLORS[idx] ?? LETTER_COLORS[0]!
}

export function letterAvatarChar(nickname: string): string {
  const first = Array.from(nickname.trim())[0] ?? '?'
  return first.toUpperCase()
}
