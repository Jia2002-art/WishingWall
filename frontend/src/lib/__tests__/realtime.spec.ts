import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  BACKOFF_STEPS,
  HIDDEN_DISCONNECT_GRACE_MS,
  RealtimeError,
  WallSocket,
  checkSeq,
  decodeServerFrame,
  isSessionExpiredError,
  newOpId,
  nextBackoffDelay,
  parseServerFrames,
  pinSelfFirst,
  presenceToUser,
  wallSocketUrl,
  watchHiddenGrace,
} from '../realtime'

describe('realtime backoff', () => {
  it('follows 0.5s → 1s → 2s → 4s → 5s and caps at 5s', () => {
    const samples = BACKOFF_STEPS.map((base, attempt) => {
      const delay = nextBackoffDelay(attempt, () => 0)
      expect(delay).toBe(base)
      return delay
    })
    expect(samples).toEqual([500, 1000, 2000, 4000, 5000])
    expect(nextBackoffDelay(10, () => 0)).toBe(5000)
  })

  it('adds bounded jitter (up to +20%)', () => {
    expect(nextBackoffDelay(0, () => 1)).toBe(600)
    expect(nextBackoffDelay(4, () => 0.5)).toBe(5500)
    const delay = nextBackoffDelay(2)
    expect(delay).toBeGreaterThanOrEqual(2000)
    expect(delay).toBeLessThanOrEqual(2400)
  })
})

describe('seq/epoch gate', () => {
  const state = { seq: 10, epoch: 'e1' }

  it('applies the next contiguous event', () => {
    expect(checkSeq({ seq: 11, epoch: 'e1' }, state)).toBe('apply')
  })

  it('ignores stale/duplicate events (seq <= last)', () => {
    expect(checkSeq({ seq: 10, epoch: 'e1' }, state)).toBe('ignore')
    expect(checkSeq({ seq: 3, epoch: 'e1' }, state)).toBe('ignore')
  })

  it('requests a resync on gaps or epoch change', () => {
    expect(checkSeq({ seq: 13, epoch: 'e1' }, state)).toBe('resync')
    expect(checkSeq({ seq: 11, epoch: 'e2' }, state)).toBe('resync')
  })

  it('does not resync when state has no epoch yet', () => {
    expect(checkSeq({ seq: 1, epoch: 'e1' }, { seq: 0, epoch: '' })).toBe('apply')
  })
})

describe('presence mapping', () => {
  it('maps a presence entry to the SidebarNav User shape', () => {
    const user = presenceToUser({
      userId: 7,
      nickname: '赵欣',
      avatar: { type: 'image', value: 'abc', url: '/api/static/avatars/abc.png' },
    })
    expect(user).toMatchObject({
      id: 7,
      nickname: '赵欣',
      avatarType: 'image',
      avatarValue: 'abc',
      avatarUrl: '/api/static/avatars/abc.png',
    })
  })

  it('handles letter avatars', () => {
    const user = presenceToUser({
      userId: 2,
      nickname: 'Z',
      avatar: { type: 'letter', value: '1', url: null },
    })
    expect(user.avatarType).toBe('letter')
    expect(user.avatarUrl).toBeNull()
  })
})

describe('pinSelfFirst', () => {
  const users = [1, 2, 3, 4].map((id) => ({
    id,
    username: '',
    nickname: `u${id}`,
    avatarType: 'letter',
    avatarValue: '0',
    avatarUrl: null,
  }))

  it('moves the viewer to the top while keeping the rest in order', () => {
    expect(pinSelfFirst(users, 3).map((u) => u.id)).toEqual([3, 1, 2, 4])
  })

  it('keeps the order when the viewer is already first or absent', () => {
    expect(pinSelfFirst(users, 1).map((u) => u.id)).toEqual([1, 2, 3, 4])
    expect(pinSelfFirst(users, 99).map((u) => u.id)).toEqual([1, 2, 3, 4])
    expect(pinSelfFirst(users, null).map((u) => u.id)).toEqual([1, 2, 3, 4])
  })
})

describe('helpers', () => {
  it('builds ws/wss urls from location', () => {
    expect(wallSocketUrl({ protocol: 'http:', host: 'localhost:8088' })).toBe('ws://localhost:8088/ws')
    expect(wallSocketUrl({ protocol: 'https:', host: 'wall.example.com' })).toBe(
      'wss://wall.example.com/ws',
    )
  })

  it('generates unique op ids', () => {
    const ids = new Set(Array.from({ length: 50 }, () => newOpId()))
    expect(ids.size).toBe(50)
  })

  it('detects session-expired write errors only for UNAUTHENTICATED op errors', () => {
    expect(isSessionExpiredError(new RealtimeError('UNAUTHENTICATED', '登录已失效，请重新登录'))).toBe(true)
    expect(isSessionExpiredError(new RealtimeError('FORBIDDEN', '只能操作自己的评论'))).toBe(false)
    expect(isSessionExpiredError(new Error('UNAUTHENTICATED'))).toBe(false)
    expect(isSessionExpiredError(null)).toBe(false)
  })
})

describe('hidden-tab grace', () => {
  let hidden = false
  const setHidden = (next: boolean): void => {
    hidden = next
    document.dispatchEvent(new Event('visibilitychange'))
  }

  beforeEach(() => {
    hidden = false
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
  })
  afterEach(() => {
    vi.useRealTimers()
    delete (document as { hidden?: boolean }).hidden
  })

  it('uses a 10 minute grace period', () => {
    expect(HIDDEN_DISCONNECT_GRACE_MS).toBe(10 * 60 * 1000)
  })

  it('keeps the socket for brief tab switches and resumes without reconnecting', () => {
    vi.useFakeTimers()
    const pause = vi.fn()
    const resume = vi.fn()
    const dispose = watchHiddenGrace(pause, resume)
    setHidden(true)
    vi.advanceTimersByTime(HIDDEN_DISCONNECT_GRACE_MS - 1)
    expect(pause).not.toHaveBeenCalled()
    setHidden(false)
    vi.advanceTimersByTime(HIDDEN_DISCONNECT_GRACE_MS)
    expect(pause).not.toHaveBeenCalled()
    expect(resume).not.toHaveBeenCalled()
    dispose()
  })

  it('pauses after 10 minutes hidden and resumes exactly once on return', () => {
    vi.useFakeTimers()
    const pause = vi.fn()
    const resume = vi.fn()
    const dispose = watchHiddenGrace(pause, resume)
    setHidden(true)
    vi.advanceTimersByTime(HIDDEN_DISCONNECT_GRACE_MS)
    expect(pause).toHaveBeenCalledTimes(1)
    setHidden(true)
    expect(pause).toHaveBeenCalledTimes(1)
    setHidden(false)
    expect(resume).toHaveBeenCalledTimes(1)
    // Hide again to ensure the controller re-arms after a resume.
    setHidden(true)
    vi.advanceTimersByTime(HIDDEN_DISCONNECT_GRACE_MS)
    expect(pause).toHaveBeenCalledTimes(2)
    dispose()
    setHidden(false)
    expect(resume).toHaveBeenCalledTimes(1)
  })

  it('clears a pending timer when disposed', () => {
    vi.useFakeTimers()
    const pause = vi.fn()
    const dispose = watchHiddenGrace(pause, vi.fn())
    setHidden(true)
    dispose()
    vi.advanceTimersByTime(HIDDEN_DISCONNECT_GRACE_MS)
    expect(pause).not.toHaveBeenCalled()
  })
})

describe('batched server frames', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('parses a single object as well as an array of objects in order', () => {
    expect(parseServerFrames('{"type":"card.moved","seq":1}')).toEqual([{ type: 'card.moved', seq: 1 }])
    expect(parseServerFrames('[{"type":"a"},{"type":"b"}]')).toEqual([{ type: 'a' }, { type: 'b' }])
  })

  it('drops malformed frames and non-object entries', () => {
    expect(parseServerFrames('not json')).toEqual([])
    expect(parseServerFrames('[{"type":"a"},3,null,["x"],{"type":"b"}]')).toEqual([{ type: 'a' }, { type: 'b' }])
  })

  it('decodes UTF-8 binary frames and rejects unknown payloads', () => {
    const encoded = new TextEncoder().encode('{"type":"ping"}').buffer
    expect(decodeServerFrame(encoded)).toBe('{"type":"ping"}')
    expect(decodeServerFrame('{"type":"pong"}')).toBe('{"type":"pong"}')
    expect(decodeServerFrame(null)).toBeNull()
    expect(decodeServerFrame({})).toBeNull()
  })

  it('dispatches every message of a batched frame and answers pings', async () => {
    const sent: string[] = []
    let fake: FakeSocket | null = null
    class FakeSocket {
      static OPEN = 1
      readyState = 1
      binaryType = 'blob'
      onopen: (() => void) | null = null
      onmessage: ((ev: { data: string | ArrayBuffer }) => void) | null = null
      onclose: (() => void) | null = null
      onerror: (() => void) | null = null
      constructor() {
        fake = this
      }
      send(data: string): void {
        sent.push(data)
      }
      close(): void {
        /* noop */
      }
    }
    vi.stubGlobal('WebSocket', FakeSocket)
    const events: Array<{ type?: string; seq?: number }> = []
    const wall = new WallSocket('ws://test/ws', { onEvent: (event) => events.push(event) })
    wall.connect()
    expect(fake!.binaryType).toBe('arraybuffer')
    // Text frame (tolerated) and binary frame (what the server actually sends).
    fake!.onmessage?.({
      data: JSON.stringify([
        { type: 'ping' },
        { type: 'card.moved', seq: 1 },
        { type: 'card.like', seq: 2 },
      ]),
    })
    expect(sent.map((s) => JSON.parse(s))).toEqual([{ type: 'pong' }])
    expect(events.map((e) => e.seq)).toEqual([1, 2])

    const ack = wall.request('op-1', 'card.move', { cardId: 'c1', x: 1, y: 2 })
    const binary = new TextEncoder().encode(
      JSON.stringify([
        { type: 'card.moved', seq: 3 },
        { type: 'op.ack', opId: 'op-1', opType: 'card.move', result: { type: 'card.moved', seq: 3 } },
      ]),
    ).buffer
    fake!.onmessage?.({ data: binary })
    await expect(ack).resolves.toMatchObject({ type: 'card.moved', seq: 3 })
    expect(events.map((e) => e.seq)).toEqual([1, 2, 3])
    wall.disconnect()
  })
})
