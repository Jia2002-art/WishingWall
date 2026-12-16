import { defineStore } from 'pinia'
import { reactive, ref } from 'vue'

import { cardsApi } from '../api/cards'
import type { Card, Snapshot, WallMeta } from '../types'

export const useWallStore = defineStore('wall', () => {
  const cards = ref<Card[]>([])
  const likedIds = reactive(new Set<string>())
  const meta = reactive<WallMeta>({ total: 0, updatedAt: null })
  const updatedLabel = ref<'已保存' | '已更新'>('已更新')
  const loading = ref(true)

  function replaceLikedIds(ids: Iterable<string>): void {
    likedIds.clear()
    for (const id of ids) likedIds.add(id)
  }

  function applySnapshot(snapshot: Snapshot): void {
    cards.value = snapshot.cards
    meta.total = snapshot.total
    meta.updatedAt = snapshot.updatedAt
    updatedLabel.value = '已更新'
    replaceLikedIds(snapshot.likedCardIds)
  }

  function applyMeta(next: WallMeta, source: 'local' | 'remote' = 'local'): void {
    meta.total = next.total
    if (next.updatedAt) meta.updatedAt = next.updatedAt
    updatedLabel.value = source === 'remote' ? '已更新' : '已保存'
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

  async function load(): Promise<void> {
    try {
      const snapshot = await cardsApi.snapshot()
      applySnapshot(snapshot)
    } finally {
      loading.value = false
    }
  }

  async function createCard(x: number, y: number, contentHtml: string): Promise<Card> {
    const { card, meta: nextMeta } = await cardsApi.create({ contentHtml, x, y })
    upsertCard(card)
    applyMeta(nextMeta)
    return card
  }

  async function updateCard(cardId: string, contentHtml: string): Promise<Card> {
    const { card, meta: nextMeta } = await cardsApi.update(cardId, contentHtml)
    upsertCard(card)
    applyMeta(nextMeta)
    return card
  }

  async function moveCard(cardId: string, x: number, y: number): Promise<Card> {
    const { card, meta: nextMeta } = await cardsApi.move(cardId, x, y)
    upsertCard(card)
    applyMeta(nextMeta)
    return card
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

    // Optimistic toggle, reconciled with the server response below.
    if (wasLiked) likedIds.delete(cardId)
    else likedIds.add(cardId)
    card.likeCount = Math.max(0, previousCount + (wasLiked ? -1 : 1))

    try {
      const result = await cardsApi.like(cardId)
      if (result.liked) likedIds.add(cardId)
      else likedIds.delete(cardId)
      card.likeCount = result.count
      applyMeta(result.meta)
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
    load,
    applySnapshot,
    applyMeta,
    createCard,
    updateCard,
    moveCard,
    setLocalPosition,
    toggleLike,
  }
})
