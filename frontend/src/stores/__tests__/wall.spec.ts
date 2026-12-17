import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'

import type { Card, User } from '../../types'
import { useAuthStore } from '../auth'
import { useWallStore } from '../wall'

function makeUser(id: number): User {
  return {
    id,
    username: `user${id}`,
    nickname: `用户${id}`,
    avatarType: 'letter',
    avatarValue: String(id % 6),
    avatarUrl: null,
  }
}

function makeCard(id: string, author: User): Card {
  return {
    id,
    author,
    contentHtml: '内容',
    contentText: '内容',
    x: 100,
    y: 100,
    rotation: 0,
    emotion: 'neutral',
    emotionScore: 0,
    createdAt: '2026-12-16T00:00:00Z',
    updatedAt: '2026-12-16T00:00:00Z',
    likeCount: 0,
  }
}

describe('wall store profile updates', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('applies a user profile to cached cards, online entries and the current user', () => {
    const auth = useAuthStore()
    const me = makeUser(1)
    const other = makeUser(2)
    auth.setUser(me)
    const wall = useWallStore()
    wall.cards = [makeCard('c1', me), makeCard('c2', other)]
    wall.online = [
      { userId: 1, nickname: me.nickname, avatar: { type: 'letter', value: '1', url: null } },
      { userId: 2, nickname: other.nickname, avatar: { type: 'letter', value: '2', url: null } },
    ]

    wall.applyUserProfile({
      id: 1,
      nickname: '新昵称',
      avatarType: 'image',
      avatarValue: 'a.png',
      avatarUrl: '/api/static/uploads/avatars/a.png',
    })

    expect(wall.cards[0].author).toMatchObject({
      nickname: '新昵称',
      avatarType: 'image',
      avatarValue: 'a.png',
      avatarUrl: '/api/static/uploads/avatars/a.png',
    })
    expect(wall.cards[1].author.nickname).toBe(other.nickname)
    expect(wall.online[0].nickname).toBe('新昵称')
    expect(wall.online[0].avatar).toEqual({
      type: 'image',
      value: 'a.png',
      url: '/api/static/uploads/avatars/a.png',
    })
    expect(wall.online[1].nickname).toBe(other.nickname)
    expect(auth.user?.nickname).toBe('新昵称')
    expect(auth.user?.avatarUrl).toBe('/api/static/uploads/avatars/a.png')
  })
})
