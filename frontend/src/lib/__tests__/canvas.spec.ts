import { describe, expect, it } from 'vitest'

import {
  CANVAS_HEIGHT,
  CANVAS_WIDTH,
  CARD_EDGE_MARGIN,
  CARD_WIDTH,
  SIDEBAR_WIDTH,
  clampCardPosition,
  clientToLogical,
  estimateCardHeight,
  estimateLines,
  fitViewport,
  visualUnits,
} from '../canvas'

describe('fitViewport', () => {
  it('fits 1820x1010 with contain semantics at 1920x1080', () => {
    const v = fitViewport(1920, 1080)
    expect(v.scale).toBeCloseTo(1920 / 1820, 6)
    expect(v.offsetX).toBeCloseTo(0, 6)
    expect(v.offsetY).toBeCloseTo((1080 - CANVAS_HEIGHT * v.scale) / 2, 6)
    expect(CANVAS_WIDTH * v.scale).toBeLessThanOrEqual(1920 + 1e-6)
    expect(CANVAS_HEIGHT * v.scale).toBeLessThanOrEqual(1080 + 1e-6)
  })

  it('centers the stage when the viewport is much wider', () => {
    const v = fitViewport(1000, 1000)
    expect(v.scale).toBeCloseTo(1000 / 1820, 6)
    expect(v.offsetY).toBeCloseTo((1000 - CANVAS_HEIGHT * v.scale) / 2, 6)
    expect(v.offsetX).toBeCloseTo(0, 6)
  })

  it('centers horizontally on ultra-wide viewports', () => {
    const v = fitViewport(3000, 1010)
    expect(v.scale).toBeCloseTo(1, 6)
    expect(v.offsetX).toBeCloseTo((3000 - 1820) / 2, 6)
    expect(v.offsetY).toBeCloseTo(0, 6)
  })
})

describe('clientToLogical', () => {
  it('maps viewport pixels to logical coordinates using the stage rect', () => {
    // Stage rendered at half scale, offset by (100, 50).
    const rect = { left: 100, top: 50, width: CANVAS_WIDTH * 0.5, height: CANVAS_HEIGHT * 0.5 }
    expect(clientToLogical(100, 50, rect)).toEqual({ x: 0, y: 0 })
    expect(clientToLogical(201, 51, rect)).toEqual({ x: 202, y: 2 })
    expect(clientToLogical(1010, 555, rect)).toEqual({ x: 1820, y: 1010 })
  })
})

describe('card geometry parity with backend', () => {
  it('counts wide glyphs as 1 unit and narrow glyphs as 0.5', () => {
    expect(visualUnits('你好')).toBe(2)
    expect(visualUnits('ab')).toBe(1)
    expect(visualUnits('a你')).toBe(1.5)
    expect(visualUnits('a\nb')).toBe(1)
  })

  it('estimates lines and heights matching the Figma frames', () => {
    const fiveLines =
      '点赞这次新上行的财务审批系统！ 以前报销流程简直是职场黑洞，现在手机上一键提交，进度透明化，平均打款时间缩短了一半。这种能实实在在减少无效内耗的工具升级，建议全公司推广。'
    expect(estimateLines(fiveLines)).toBe(5)
    expect(estimateCardHeight(fiveLines)).toBe(204)

    const twoLines = '这段时间 IT 服务台的响应速度明显变快了，报修当天基本都能解决。'
    expect(estimateLines(twoLines)).toBe(2)
    expect(estimateCardHeight(twoLines)).toBe(138)
  })

  it('caps line estimation at 10 lines for clamp purposes', () => {
    expect(estimateLines('字'.repeat(480))).toBe(10)
    expect(estimateCardHeight('字'.repeat(480))).toBe(94 + 220)
    expect(estimateLines('')).toBe(1)
  })

  it('clamps card centers inside the visible logical canvas (clear of the sidebar)', () => {
    expect(clampCardPosition(0, 0, 204)).toEqual({
      x: SIDEBAR_WIDTH + CARD_EDGE_MARGIN + CARD_WIDTH / 2,
      y: 102,
    })
    expect(clampCardPosition(5000, 5000, 204)).toEqual({ x: 1820 - 150, y: 1010 - 102 })
    expect(clampCardPosition(600.5, 400.25, 204)).toEqual({ x: 600.5, y: 400.25 })
  })
})
