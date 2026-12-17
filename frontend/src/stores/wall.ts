import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'

import {
  RealtimeError,
  WallSocket,
  checkSeq,
  newOpId,
  wallSocketUrl,
} from '../lib/realtime'
import type {
  Card,
  PresenceEntry,
  RealtimeStatus,
  SyncSnapshot,
  User,
  WallEvent,
  WallMeta,
} from '../types'
import { useAuthStore } from './auth'

const LOCAL_OP_MEMORY_MS = 15000

export const useWallStore = defineStore('wall', () => {
  const auth = useAuthStore()

  const cards = ref<Card[]>([])
  const likedIds = reactive(new Set<string>())
  const meta = reactive<WallMeta>({ total: 0, updatedAt: null })
  const updatedLabel = ref<'已保存' | '已更新'>('已更新')
  const loading = ref(true)
  const online = ref<PresenceEntry[]>([])
  const connection = ref<RealtimeStatus>('connecting')
  const epoch = ref('')
  const lastSeq = ref(0)

  let socket: WallSocket | null = null
  let awaitingSnapshot = false
  let pendingEvents: WallEvent[] = []
  const localOpIds = new Set<string>()

  function replaceLikedIds(ids: Iterable<string>): void {
    likedIds.clear()
    for (const id of ids) likedIds.add(id)
  }

  function upsertCard(card: Card): void {
    const index = cards.value.findIndex((item) => item.id === card.id)
    if (index === -1) {
      cards.value = [...cards.value, card]
    } else {
      const next = cards.value.slice()
      next[index] = card
      cards.value = next
    }
  }

  function applyMeta(next: WallMeta | undefined, source: 'local' | 'remote'): void {
    if (!next) return
    meta.total = next.total
    if (next.updatedAt) meta.updatedAt = next.updatedAt
    updatedLabel.value = source === 'local' ? '已保存' : '已更新'
  }

  function applySnapshot(snapshot: SyncSnapshot): void {
    cards.value = snapshot.cards
    meta.total = snapshot.meta.total
    meta.updatedAt = snapshot.meta.updatedAt
    updatedLabel.value = '已更新'
    replaceLikedIds(snapshot.likedCardIds)
    online.value = snapshot.online
    epoch.value = snapshot.epoch
    lastSeq.value = snapshot.seq
    loading.value = false
  }

  /** Apply a user's nickname/avatar to every cached copy (cards, online list, self). */
  function applyUserProfile(profile: Pick<User, 'id' | 'nickname' | 'avatarType' | 'avatarValue' | 'avatarUrl'>): void {
    if (cards.value.some((card) => card.author.id === profile.id)) {
      cards.value = cards.value.map((card) =>
        card.author.id === profile.id
          ? {
              ...card,
              author: {
                ...card.author,
                nickname: profile.nickname,
                avatarType: profile.avatarType,
                avatarValue: profile.avatarValue,
                avatarUrl: profile.avatarUrl,
              },
            }
          : card,
      )
    }
    if (online.value.some((entry) => entry.userId === profile.id)) {
      online.value = online.value.map((entry) =>
        entry.userId === profile.id
          ? {
              ...entry,
              nickname: profile.nickname,
              avatar: {
                type: profile.avatarType,
                value: profile.avatarValue,
                url: profile.avatarUrl,
              },
            }
          : entry,
      )
    }
    if (auth.user && auth.user.id === profile.id) {
      auth.setUser({
        ...auth.user,
        nickname: profile.nickname,
        avatarType: profile.avatarType,
        avatarValue: profile.avatarValue,
        avatarUrl: profile.avatarUrl,
      })
    }
  }

  function requestResync(): void {
    if (awaitingSnapshot) return
    awaitingSnapshot = true
    pendingEvents = []
    if (socket) socket.requestSnapshot()
  }

  function applyCardEvent(event: WallEvent, forceLocal = false): void {
    const decision = checkSeq(
      { seq: event.seq, epoch: event.epoch },
      { seq: lastSeq.value, epoch: epoch.value },
    )
    if (decision === 'ignore') return
    if (decision === 'resync') {
      requestResync()
      return
    }
    if (typeof event.seq === 'number') lastSeq.value = event.seq

    const isLocal = forceLocal || (!!event.opId && localOpIds.has(event.opId))
    const source: 'local' | 'remote' = isLocal ? 'local' : 'remote'

    switch (event.type) {
      case 'card.created': {
        const card = event.card as Card | undefined
        if (card) upsertCard(card)
        applyMeta(event.meta, source)
        break
      }
      case 'card.updated': {
        const incoming = event.card as Card | undefined
        if (!incoming) break
        const existing = cards.value.find((item) => item.id === incoming.id)
        if (existing) {
          const oldTime = Date.parse(existing.updatedAt)
          const newTime = Date.parse(incoming.updatedAt)
          if (!Number.isNaN(oldTime) && !Number.isNaN(newTime) && newTime < oldTime) break
        }
        // Preserve nothing from the old card: server payload is authoritative.
        upsertCard(incoming)
        applyMeta(event.meta, source)
        break
      }
      case 'card.moved': {
        const card = cards.value.find((item) => item.id === event.id)
        if (card) {
          card.x = Number(event.x)
          card.y = Number(event.y)
          if (typeof event.updatedAt === 'string') card.updatedAt = event.updatedAt
        }
        applyMeta(event.meta, source)
        break
      }
      case 'card.like': {
        const cardId = String(event.cardId ?? '')
        const card = cards.value.find((item) => item.id === cardId)
        if (card) card.likeCount = Number(event.count ?? 0)
        if (event.actorId && event.actorId === auth.user?.id) {
          if (event.liked) likedIds.add(cardId)
          else likedIds.delete(cardId)
        }
        applyMeta(event.meta, source)
        break
      }
      case 'user.updated': {
        const userId = Number(event.userId)
        const avatar = event.avatar as
          | { type?: string; value?: string; url?: string | null }
          | undefined
        const nickname = typeof event.nickname === 'string' ? event.nickname : ''
        if (!Number.isFinite(userId) || !avatar || !nickname) break
        applyUserProfile({
          id: userId,
          nickname,
          avatarType: avatar.type ?? 'letter',
          avatarValue: avatar.value ?? '0',
          avatarUrl: avatar.url ?? null,
        })
        break
      }
      default:
        break
    }
  }

  function handleEvent(event: WallEvent): void {
    if (event.type === 'sync.snapshot') {
      applySnapshot(event as unknown as SyncSnapshot)
      awaitingSnapshot = false
      const queued = pendingEvents
      pendingEvents = []
      for (const item of queued) applyCardEvent(item)
      return
    }
    if (event.type === 'presence.updated') {
      online.value = (event.online as PresenceEntry[]) ?? []
      return
    }
    if (event.type === 'meta.updated') {
      applyMeta(event.meta ?? { total: Number(event.total ?? meta.total), updatedAt: String(event.updatedAt ?? '') }, 'remote')
      return
    }
    if (event.type !== 'user.updated' && !event.type?.startsWith('card.')) return
    if (awaitingSnapshot) {
      pendingEvents.push(event)
      return
    }
    applyCardEvent(event)
  }

  function ensureSocket(): WallSocket {
    if (!socket) {
      socket = new WallSocket(wallSocketUrl(), {
        onStatus: (status) => {
          connection.value = status
          if (status === 'offline') loading.value = false
        },
        onEvent: (event) => handleEvent(event),
      })
    }
    return socket
  }

  /** Open the stream for the current identity (call after auth is restored / on auth change). */
  function connect(): void {
    ensureSocket().connect()
  }

  /** Identity changed (login / register / logout): reopen with fresh cookie + snapshot. */
  function reconnect(): void {
    awaitingSnapshot = false
    pendingEvents = []
    loading.value = cards.value.length === 0
    ensureSocket().restart()
  }

  function disconnect(): void {
    if (socket) {
      socket.disconnect()
      socket = null
    }
  }

  async function sendCardOp(
    opType: string,
    payload: Record<string, unknown>,
  ): Promise<WallEvent> {
    if (!socket) throw new RealtimeError('OFFLINE', '连接已断开，正在重连…')
    const opId = newOpId()
    localOpIds.add(opId)
    window.setTimeout(() => localOpIds.delete(opId), LOCAL_OP_MEMORY_MS)
    try {
      const result = await socket.request(opId, opType, payload)
      // The origin also receives the broadcast copy of this event; applying the ack
      // result immediately keeps the UI snappy and reconciles optimistic state.
      if (result && typeof result === 'object' && typeof result.type === 'string') {
        applyCardEvent({ ...result, opId: result.opId ?? opId } as WallEvent, true)
      }
      return result
    } catch (err) {
      localOpIds.delete(opId)
      throw err
    }
  }

  async function createCard(x: number, y: number, contentHtml: string): Promise<Card> {
    const result = await sendCardOp('card.create', { x, y, contentHtml })
    const card = result.card as Card
    if (!card) throw new RealtimeError('ERROR', '发表失败，请稍后重试')
    return card
  }

  async function updateCard(cardId: string, contentHtml: string): Promise<Card> {
    const result = await sendCardOp('card.update', { cardId, contentHtml })
    return (result.card as Card) ?? (cards.value.find((item) => item.id === cardId) as Card)
  }

  async function moveCard(cardId: string, x: number, y: number): Promise<void> {
    await sendCardOp('card.move', { cardId, x, y })
  }

  function setLocalPosition(cardId: string, x: number, y: number): void {
    const card = cards.value.find((item) => item.id === cardId)
    if (card) {
      card.x = x
      card.y = y
    }
  }

  async function toggleLike(cardId: string): Promise<void> {
    const card = cards.value.find((item) => item.id === cardId)
    if (!card) return
    const wasLiked = likedIds.has(cardId)
    const previousCount = card.likeCount

    // Optimistic toggle, reconciled with the ack / broadcast below.
    if (wasLiked) likedIds.delete(cardId)
    else likedIds.add(cardId)
    card.likeCount = Math.max(0, previousCount + (wasLiked ? -1 : 1))

    try {
      const result = await sendCardOp('card.like', { cardId })
      if (result.liked) likedIds.add(cardId)
      else likedIds.delete(cardId)
      card.likeCount = Number(result.count ?? card.likeCount)
    } catch (err) {
      if (wasLiked) likedIds.add(cardId)
      else likedIds.delete(cardId)
      card.likeCount = previousCount
      throw err
    }
  }

  return {
    cards,
    likedIds,
    meta,
    updatedLabel,
    loading,
    online,
    connection,
    epoch,
    lastSeq,
    connect,
    reconnect,
    disconnect,
    applySnapshot,
    applyMeta,
    applyUserProfile,
    createCard,
    updateCard,
    moveCard,
    setLocalPosition,
    toggleLike,
  }
})
