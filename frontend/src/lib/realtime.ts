import type { PresenceEntry, RealtimeStatus, User, WallEvent } from '../types'

export class RealtimeError extends Error {
  readonly code: string

  constructor(code: string, message: string) {
    super(message)
    this.name = 'RealtimeError'
    this.code = code
  }
}

/** Write rejected because the session expired / was revoked elsewhere. */
export function isSessionExpiredError(err: unknown): boolean {
  return err instanceof RealtimeError && err.code === 'UNAUTHENTICATED'
}

/** Reconnect backoff base delays in ms: 0.5s → 1s → 2s → 4s → 5s (capped). */
export const BACKOFF_STEPS = [500, 1000, 2000, 4000, 5000]

export function nextBackoffDelay(attempt: number, random: () => number = Math.random): number {
  const base = BACKOFF_STEPS[Math.min(Math.max(attempt, 0), BACKOFF_STEPS.length - 1)]
  const jitter = base * 0.2 * random()
  return Math.round(base + jitter)
}

export type SeqDecision = 'apply' | 'ignore' | 'resync'

/** Decide how to treat an incoming business event against the last applied seq/epoch. */
export function checkSeq(
  event: { seq?: number; epoch?: string },
  state: { seq: number; epoch: string },
): SeqDecision {
  if (event.epoch && state.epoch && event.epoch !== state.epoch) return 'resync'
  if (typeof event.seq === 'number') {
    if (event.seq <= state.seq) return 'ignore'
    if (event.seq > state.seq + 1) return 'resync'
  }
  return 'apply'
}

export function newOpId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  // Fallback for old browsers / non-secure contexts.
  return 'op-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12)
}

export function presenceToUser(entry: PresenceEntry): User {
  return {
    id: entry.userId,
    username: '',
    nickname: entry.nickname,
    avatarType: entry.avatar?.type ?? 'letter',
    avatarValue: entry.avatar?.value ?? '0',
    avatarUrl: entry.avatar?.url ?? null,
  }
}

/**
 * Pin the viewer's own presence entry to the top of the online list. Guests
 * (no selfId) or viewers not listed yet keep the server's connection order.
 */
export function pinSelfFirst(users: User[], selfId: number | null | undefined): User[] {
  if (selfId == null) return users
  const index = users.findIndex((u) => u.id === selfId)
  if (index <= 0) return users
  return [users[index], ...users.slice(0, index), ...users.slice(index + 1)]
}

export function wallSocketUrl(locationLike: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const scheme = locationLike.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${locationLike.host}/ws`
}

/**
 * Decode one server frame into message objects. The server sends either a
 * single JSON object or, when its outbound queue has a backlog, a JSON array
 * of objects batched into one frame (order preserved). Unknown / non-object
 * entries are dropped.
 */
export function parseServerFrames(raw: string): Array<Record<string, unknown>> {
  let data: unknown
  try {
    data = JSON.parse(raw)
  } catch {
    return []
  }
  const items = Array.isArray(data) ? data : [data]
  const messages: Array<Record<string, unknown>> = []
  for (const item of items) {
    if (item && typeof item === 'object' && !Array.isArray(item)) {
      messages.push(item as Record<string, unknown>)
    }
  }
  return messages
}

/** Server frames arrive as UTF-8 binary (ArrayBuffer); tolerate text too. */
export function decodeServerFrame(data: unknown): string | null {
  if (typeof data === 'string') return data
  // Avoid `instanceof ArrayBuffer` alone: it fails across JS realms (iframes,
  // some test environments). Tag + view checks work for both realms.
  if (
    Object.prototype.toString.call(data) === '[object ArrayBuffer]' ||
    ArrayBuffer.isView(data)
  ) {
    return new TextDecoder().decode(data as ArrayBuffer)
  }
  return null
}

interface PendingRequest {
  resolve: (result: WallEvent) => void
  reject: (err: Error) => void
  timer: number
}

export interface WallSocketHandlers {
  onStatus?: (status: RealtimeStatus) => void
  onEvent?: (event: WallEvent) => void
}

const MONITOR_INTERVAL = 5000
const DEAD_AFTER_MS = 45000

/** Hidden tabs keep the socket for this long before releasing it (10 min). */
export const HIDDEN_DISCONNECT_GRACE_MS = 10 * 60 * 1000

/**
 * Release the wall stream once the tab has been hidden for the grace period and
 * reopen it as soon as the tab is visible again. Brief tab switches stay
 * connected (no reconnect churn); long background stays give the slot back.
 * Returns a dispose function.
 */
export function watchHiddenGrace(
  onPause: () => void,
  onResume: () => void,
  graceMs: number = HIDDEN_DISCONNECT_GRACE_MS,
): () => void {
  let timer: number | null = null
  let paused = false

  const sync = (): void => {
    if (document.hidden) {
      if (paused || timer !== null) return
      timer = window.setTimeout(() => {
        timer = null
        if (!document.hidden) return
        paused = true
        onPause()
      }, graceMs)
      return
    }
    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
    }
    if (paused) {
      paused = false
      onResume()
    }
  }

  document.addEventListener('visibilitychange', sync)
  return () => {
    document.removeEventListener('visibilitychange', sync)
    if (timer !== null) window.clearTimeout(timer)
    timer = null
  }
}

export class WallSocket {
  private readonly url: string
  private readonly handlers: WallSocketHandlers
  private socket: WebSocket | null = null
  private status: RealtimeStatus = 'connecting'
  private attempt = 0
  private manualClose = false
  private reconnectTimer: number | null = null
  private monitorTimer: number | null = null
  private lastMessageAt = 0
  private pending = new Map<string, PendingRequest>()

  constructor(url: string, handlers: WallSocketHandlers = {}) {
    this.url = url
    this.handlers = handlers
  }

  get currentStatus(): RealtimeStatus {
    return this.status
  }

  connect(): void {
    this.manualClose = false
    this.open()
  }

  /** Drop the current socket and open a new one immediately (used after login/logout). */
  restart(): void {
    this.clearTimers()
    this.attempt = 0
    const old = this.socket
    this.socket = null
    if (old) {
      old.onopen = null
      old.onmessage = null
      old.onclose = null
      old.onerror = null
      try {
        old.close(1000, 'restart')
      } catch {
        /* ignore */
      }
    }
    this.rejectPending('连接已重置，请重试')
    this.manualClose = false
    this.setStatus('connecting')
    this.open()
  }

  disconnect(): void {
    this.manualClose = true
    this.clearTimers()
    const old = this.socket
    this.socket = null
    if (old) {
      old.onopen = null
      old.onmessage = null
      old.onclose = null
      old.onerror = null
      try {
        old.close(1000, 'client logout')
      } catch {
        /* ignore */
      }
    }
    this.rejectPending('连接已断开，请重试')
    this.setStatus('offline')
  }

  sendRaw(payload: Record<string, unknown>): boolean {
    const socket = this.socket
    if (!socket || socket.readyState !== WebSocket.OPEN) return false
    try {
      socket.send(JSON.stringify(payload))
      return true
    } catch {
      return false
    }
  }

  request(opId: string, opType: string, payload: Record<string, unknown>, timeoutMs = 8000): Promise<WallEvent> {
    return new Promise<WallEvent>((resolve, reject) => {
      const socket = this.socket
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        reject(new RealtimeError('OFFLINE', '连接已断开，正在重连…'))
        return
      }
      const timer = window.setTimeout(() => {
        this.pending.delete(opId)
        reject(new RealtimeError('TIMEOUT', '操作超时，请重试'))
      }, timeoutMs)
      this.pending.set(opId, { resolve, reject, timer })
      try {
        socket.send(JSON.stringify({ type: opType, opId, ...payload }))
      } catch {
        window.clearTimeout(timer)
        this.pending.delete(opId)
        reject(new RealtimeError('OFFLINE', '连接已断开，正在重连…'))
      }
    })
  }

  requestSnapshot(): void {
    this.sendRaw({ type: 'sync.request' })
  }

  // ---------------------------------------------------------------- internals

  private setStatus(next: RealtimeStatus): void {
    if (this.status === next) return
    this.status = next
    this.handlers.onStatus?.(next)
  }

  private open(): void {
    let socket: WebSocket
    try {
      socket = new WebSocket(this.url)
    } catch {
      this.setStatus('offline')
      this.scheduleReconnect()
      return
    }
    this.socket = socket
    // The server sends UTF-8 JSON as binary frames (pre-encoded bytes straight
    // from its outbound queue), so read them as ArrayBuffer + TextDecoder.
    socket.binaryType = 'arraybuffer'
    this.lastMessageAt = Date.now()

    socket.onopen = () => {
      if (this.socket !== socket) return
      this.attempt = 0
      this.lastMessageAt = Date.now()
      this.setStatus('online')
      this.startMonitor()
    }
    socket.onmessage = (message: MessageEvent) => {
      if (this.socket !== socket) return
      this.lastMessageAt = Date.now()
      const raw = decodeServerFrame(message.data)
      if (raw === null) return
      for (const event of parseServerFrames(raw)) {
        this.dispatch(event as unknown as WallEvent)
      }
    }
    socket.onerror = () => {
      // onclose always follows; nothing to do here.
    }
    socket.onclose = () => {
      if (this.socket !== socket) return
      this.socket = null
      this.clearMonitor()
      this.rejectPending('连接已断开，请重试')
      if (this.manualClose) {
        this.setStatus('offline')
        return
      }
      this.setStatus('offline')
      this.scheduleReconnect()
    }
  }

  /** Handle one message object decoded from a single or batched server frame. */
  private dispatch(event: WallEvent): void {
    if (event.type === 'ping') {
      this.sendRaw({ type: 'pong' })
      return
    }
    if (event.type === 'pong') return
    if (event.type === 'op.ack' || event.type === 'op.error') {
      const opId = typeof event.opId === 'string' ? event.opId : null
      const pending = opId ? this.pending.get(opId) : undefined
      if (!pending || !opId) return
      this.pending.delete(opId)
      window.clearTimeout(pending.timer)
      if (event.type === 'op.ack') {
        pending.resolve((event.result as WallEvent) ?? event)
      } else {
        const code = typeof event.code === 'string' ? event.code : 'ERROR'
        const msg = typeof event.message === 'string' ? event.message : '操作失败，请稍后重试'
        pending.reject(new RealtimeError(code, msg))
      }
      return
    }
    this.handlers.onEvent?.(event)
  }

  private scheduleReconnect(): void {
    if (this.manualClose) return
    this.clearTimers()
    const delay = nextBackoffDelay(this.attempt)
    this.attempt += 1
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      if (!this.manualClose) this.open()
    }, delay)
  }

  private rejectPending(message: string): void {
    for (const [opId, pending] of this.pending) {
      window.clearTimeout(pending.timer)
      pending.reject(new RealtimeError('OFFLINE', message))
      this.pending.delete(opId)
    }
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    this.clearMonitor()
  }

  private startMonitor(): void {
    this.clearMonitor()
    this.monitorTimer = window.setInterval(() => {
      if (this.status !== 'online') return
      if (Date.now() - this.lastMessageAt > DEAD_AFTER_MS) {
        // Server pings every 15s; silence means a dead link — force a reconnect.
        const socket = this.socket
        this.socket = null
        if (socket) {
          socket.onclose = null
          socket.onmessage = null
          try {
            socket.close()
          } catch {
            /* ignore */
          }
        }
        this.clearMonitor()
        this.rejectPending('连接已断开，请重试')
        this.setStatus('offline')
        this.scheduleReconnect()
      }
    }, MONITOR_INTERVAL)
  }

  private clearMonitor(): void {
    if (this.monitorTimer !== null) {
      window.clearInterval(this.monitorTimer)
      this.monitorTimer = null
    }
  }
}
