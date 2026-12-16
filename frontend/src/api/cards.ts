import type { Card, Snapshot, WallMeta } from '../types'
import { apiRequest } from './http'

export interface CardMutationResponse {
  card: Card
  meta: WallMeta
}

export interface LikeResponse {
  cardId: string
  count: number
  liked: boolean
  meta: WallMeta
}

const enc = encodeURIComponent

export const cardsApi = {
  snapshot(): Promise<Snapshot> {
    return apiRequest<Snapshot>('GET', '/api/cards')
  },
  create(payload: { contentHtml: string; x: number; y: number }): Promise<CardMutationResponse> {
    return apiRequest<CardMutationResponse>('POST', '/api/cards', payload)
  },
  update(cardId: string, contentHtml: string): Promise<CardMutationResponse> {
    return apiRequest<CardMutationResponse>('PATCH', `/api/cards/${enc(cardId)}`, { contentHtml })
  },
  move(cardId: string, x: number, y: number): Promise<CardMutationResponse> {
    return apiRequest<CardMutationResponse>('POST', `/api/cards/${enc(cardId)}/move`, { x, y })
  },
  like(cardId: string): Promise<LikeResponse> {
    return apiRequest<LikeResponse>('POST', `/api/cards/${enc(cardId)}/like`)
  },
}
