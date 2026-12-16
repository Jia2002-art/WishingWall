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

export type ToolName = 'select' | 'add' | 'hand'
