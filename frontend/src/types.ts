export type Emotion = 'positive' | 'neutral' | 'negative'

export interface User {
  id: number
  username: string
  nickname: string
  avatarType: 'image' | 'letter' | string
  avatarValue: string
  avatarUrl: string | null
  isDemo?: boolean
}

export interface Card {
  id: string
  author: User
  contentHtml: string
  contentText: string
  x: number
  y: number
  rotation: number
  emotion: Emotion
  emotionScore: number
  createdAt: string
  updatedAt: string
  likeCount: number
  likedByMe?: boolean
}

export interface WallMeta {
  total: number
  updatedAt: string | null
}

export interface Snapshot {
  cards: Card[]
  total: number
  updatedAt: string | null
  likedCardIds: string[]
}

export interface PresenceEntry {
  userId: number
  nickname: string
  avatar: {
    type: string
    value: string
    url: string | null
  }
}

export interface SyncSnapshot {
  type: 'sync.snapshot'
  epoch: string
  seq: number
  cards: Card[]
  likedCardIds: string[]
  online: PresenceEntry[]
  meta: WallMeta
}

export interface WallEvent {
  type: string
  seq?: number
  epoch?: string
  opId?: string | null
  actorId?: number | null
  meta?: WallMeta
  [key: string]: unknown
}

export type RealtimeStatus = 'connecting' | 'online' | 'offline'

export type ToolName = 'select' | 'add' | 'hand'
