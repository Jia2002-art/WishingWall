export const CANVAS_WIDTH = 1820
export const CANVAS_HEIGHT = 1010

// Sticker geometry (logical px). Kept in sync with backend/app/services/card_rules.py.
export const CARD_WIDTH = 300
export const CARD_PADDING = 24
export const CARD_TEXT_WIDTH = CARD_WIDTH - CARD_PADDING * 2
export const CARD_FONT_SIZE = 14
export const CARD_LINE_HEIGHT = 22
export const CARD_FOOTER_HEIGHT = 30
export const CARD_FOOTER_GAP = 16
export const CARD_MAX_LINES = 10
export const CARD_CHROME_HEIGHT = CARD_PADDING * 2 + CARD_FOOTER_HEIGHT + CARD_FOOTER_GAP
export const CARD_UNITS_PER_LINE = CARD_TEXT_WIDTH / CARD_FONT_SIZE

/** Fixed left sidebar inside the logical stage; cards must never sit underneath it. */
export const SIDEBAR_WIDTH = 72
/** Small breathing room so the rotated edge of a card also clears the sidebar. */
export const CARD_EDGE_MARGIN = 12
export const CARD_SAFE_LEFT = SIDEBAR_WIDTH + CARD_EDGE_MARGIN

export interface Viewport {
  scale: number
  offsetX: number
  offsetY: number
}

export interface RectLike {
  left: number
  top: number
  width: number
  height?: number
}

/** Fit the fixed 1820x1010 stage into the container with `contain` semantics. */
export function fitViewport(containerWidth: number, containerHeight: number): Viewport {
  const safeW = Math.max(containerWidth, 1)
  const safeH = Math.max(containerHeight, 1)
  const scale = Math.min(safeW / CANVAS_WIDTH, safeH / CANVAS_HEIGHT)
  return {
    scale,
    offsetX: (safeW - CANVAS_WIDTH * scale) / 2,
    offsetY: (safeH - CANVAS_HEIGHT * scale) / 2,
  }
}

/** Convert a client (viewport) point into logical canvas coordinates. */
export function clientToLogical(clientX: number, clientY: number, stageRect: RectLike) {
  const scale = stageRect.width / CANVAS_WIDTH
  return {
    x: (clientX - stageRect.left) / scale,
    y: (clientY - stageRect.top) / scale,
  }
}

export function visualUnits(text: string): number {
  let units = 0
  for (const ch of text) {
    if (ch === '\n') continue
    const code = ch.codePointAt(0) ?? 0
    units += code >= 0x1100 ? 1 : 0.5
  }
  return units
}

export function estimateLines(text: string): number {
  const lines = Math.max(1, Math.ceil(visualUnits(text) / CARD_UNITS_PER_LINE))
  return Math.min(lines, CARD_MAX_LINES)
}

export function estimateCardHeight(text: string): number {
  return CARD_CHROME_HEIGHT + estimateLines(text) * CARD_LINE_HEIGHT
}

function round2(n: number): number {
  return Math.round(n * 100) / 100
}

/** Clamp the card center so the whole body stays inside the visible logical canvas. */
export function clampCardPosition(x: number, y: number, cardHeight: number) {
  const halfW = CARD_WIDTH / 2
  const halfH = Math.min(Math.max(cardHeight, 0), CANVAS_HEIGHT) / 2
  return {
    x: round2(Math.min(Math.max(x, CARD_SAFE_LEFT + halfW), CANVAS_WIDTH - halfW)),
    y: round2(Math.min(Math.max(y, halfH), CANVAS_HEIGHT - halfH)),
  }
}
