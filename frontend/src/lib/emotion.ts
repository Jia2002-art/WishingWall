import { CANVAS_WIDTH, estimateCardHeight } from './canvas'
import type { Emotion } from '../types'

/** Fixed display order: positive (left), neutral (middle), negative (right). */
export const EMOTION_ORDER: readonly Emotion[] = ['positive', 'neutral', 'negative']

/** Overview bar geometry (logical px). Narrow segments omit their text label. */
export const RATIO_BAR_WIDTH = 440
export const RATIO_LABEL_MIN_PX = 68

export interface EmotionShares {
  total: number
  counts: Record<Emotion, number>
  /** Integer percentages summing to 100 (largest remainder method); all 0 when empty. */
  percents: Record<Emotion, number>
}

/**
 * Emotion distribution for the overview bar.
 * Rounds to whole percentages with the largest remainder method so the three
 * segments always add up to 100 (ties resolved by EMOTION_ORDER).
 */
export function computeEmotionShares(cards: ReadonlyArray<{ emotion: Emotion }>): EmotionShares {
  const counts: Record<Emotion, number> = { positive: 0, neutral: 0, negative: 0 }
  for (const card of cards) {
    if (card.emotion === 'positive' || card.emotion === 'negative' || card.emotion === 'neutral') {
      counts[card.emotion] += 1
    } else {
      counts.neutral += 1
    }
  }
  const total = counts.positive + counts.neutral + counts.negative
  const percents: Record<Emotion, number> = { positive: 0, neutral: 0, negative: 0 }
  if (total > 0) {
    const entries = EMOTION_ORDER.map((emotion, order) => {
      const raw = (counts[emotion] * 100) / total
      const floor = Math.floor(raw)
      return { emotion, order, floor, remainder: raw - floor }
    })
    let remaining = 100 - entries.reduce((sum, item) => sum + item.floor, 0)
    for (const item of entries) percents[item.emotion] = item.floor
    const byRemainder = entries
      .slice()
      .sort((a, b) => b.remainder - a.remainder || a.order - b.order)
    for (const item of byRemainder) {
      if (remaining <= 0) break
      percents[item.emotion] += 1
      remaining -= 1
    }
  }
  return { total, counts, percents }
}

// ---------------------------------------------------------------- smart organise

export const ORGANIZE_COLUMN_WIDTH = 300
export const ORGANIZE_COLUMN_GAP = 32
export const ORGANIZE_CARD_GAP = 24
/** Top edge of the first card in each column (below the header overlays). */
export const ORGANIZE_TOP = 128
/** Visible area below the header overlays and padding kept under scrolled columns. */
export const ORGANIZE_TOP_MARGIN = 108
export const ORGANIZE_BOTTOM_PADDING = 24

export interface OrganizeCardInput {
  id: string
  emotion: Emotion
  y: number
  contentText: string
}

export interface OrganizeSlot {
  x: number
  y: number
  rotation: number
  column: Emotion
  /** Estimated card height; used to keep scrolled columns in view. */
  height: number
}

/** Horizontal center (logical canvas px) of each emotion column. */
export function columnCenterX(column: Emotion): number {
  const totalWidth =
    EMOTION_ORDER.length * ORGANIZE_COLUMN_WIDTH +
    (EMOTION_ORDER.length - 1) * ORGANIZE_COLUMN_GAP
  const startX = (CANVAS_WIDTH - totalWidth) / 2
  const index = Math.max(0, EMOTION_ORDER.indexOf(column))
  return startX + index * (ORGANIZE_COLUMN_WIDTH + ORGANIZE_COLUMN_GAP) + ORGANIZE_COLUMN_WIDTH / 2
}

/**
 * Derived layout for the "smart organise" view (SPEC §6.4).
 * Pure function: never mutates cards, never touches the network/storage.
 * Columns are horizontally centered, cards are sorted by their original y
 * (stable on ties), stacked with a 24px gap and flattened to rotation 0.
 */
export function organizeLayout(
  cards: ReadonlyArray<OrganizeCardInput>,
): Map<string, OrganizeSlot> {
  const slots = new Map<string, OrganizeSlot>()
  const columns = new Map<Emotion, OrganizeCardInput[]>()
  for (const emotion of EMOTION_ORDER) columns.set(emotion, [])
  cards.forEach((card) => {
    const column: Emotion = EMOTION_ORDER.includes(card.emotion) ? card.emotion : 'neutral'
    columns.get(column)!.push(card)
  })

  for (const emotion of EMOTION_ORDER) {
    const column = columns.get(emotion)!
    const ordered = column
      .map((card, index) => ({ card, index }))
      .sort((a, b) => a.card.y - b.card.y || a.index - b.index)
    const x = columnCenterX(emotion)
    let cursor = ORGANIZE_TOP
    for (const { card } of ordered) {
      const height = estimateCardHeight(card.contentText)
      slots.set(card.id, { x, y: cursor + height / 2, rotation: 0, column: emotion, height })
      cursor += height + ORGANIZE_CARD_GAP
    }
  }
  return slots
}
