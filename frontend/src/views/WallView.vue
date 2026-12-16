<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { errorMessage } from '../api/http'
import AuthModal from '../components/AuthModal.vue'
import ComposeModal from '../components/ComposeModal.vue'
import SidebarNav from '../components/SidebarNav.vue'
import StickerCard from '../components/StickerCard.vue'
import ToastHost from '../components/ToastHost.vue'
import TopInfo from '../components/TopInfo.vue'
import WallToolbar from '../components/WallToolbar.vue'
import {
  CANVAS_HEIGHT,
  CANVAS_WIDTH,
  clampCardPosition,
  clientToLogical,
  estimateCardHeight,
  fitViewport,
} from '../lib/canvas'
import { useAuthStore } from '../stores/auth'
import { presenceToUser } from '../lib/realtime'
import { useToastStore } from '../stores/toast'
import { useWallStore } from '../stores/wall'
import type { Card, ToolName, User } from '../types'

const auth = useAuthStore()
const wall = useWallStore()
const toast = useToastStore()

const stageRef = ref<HTMLElement | null>(null)
const viewport = reactive({ width: window.innerWidth, height: window.innerHeight })
const fit = computed(() => fitViewport(viewport.width, viewport.height))
const stageStyle = computed(() => ({
  left: `${fit.value.offsetX}px`,
  top: `${fit.value.offsetY}px`,
  transform: `scale(${fit.value.scale})`,
}))

const tool = ref<ToolName>('select')
const selectedId = ref<string | null>(null)
const draggingId = ref<string | null>(null)
const enteringIds = ref<Set<string>>(new Set())

const authModal = reactive<{ open: boolean; mode: 'login' | 'register' }>({
  open: false,
  mode: 'login',
})
const compose = reactive({
  open: false,
  mode: 'create' as 'create' | 'edit',
  cardId: null as string | null,
  x: 0,
  y: 0,
  initialHtml: '',
})
const composeSubmitting = ref(false)

const onlineUsers = computed<User[]>(() => wall.online.map(presenceToUser))

interface DragState {
  cardId: string
  pointerId: number
  offsetX: number
  offsetY: number
  originX: number
  originY: number
  startClientX: number
  startClientY: number
  moved: boolean
}
let dragState: DragState | null = null

// The realtime stream is authenticated by the session cookie, so every identity
// change (initial restore / login / register / logout) reopens it to get a fresh
// snapshot (likedCardIds, presence) for the new viewer.
watch(
  () => [auth.ready, auth.user?.id] as const,
  ([ready]) => {
    if (!ready) return
    wall.reconnect()
  },
  { immediate: true },
)

// Animate cards that appear from remote broadcasts (initial snapshot excluded).
watch(
  () => wall.cards.map((card) => card.id),
  (ids, previous) => {
    if (!previous) return
    const known = new Set(previous)
    for (const id of ids) {
      if (!known.has(id)) markEntering(id)
    }
  },
)

function onResize(): void {
  viewport.width = window.innerWidth
  viewport.height = window.innerHeight
}

function requireLogin(): boolean {
  if (auth.user) return true
  openAuth('login')
  return false
}

function openAuth(mode: 'login' | 'register'): void {
  authModal.mode = mode
  authModal.open = true
  compose.open = false
}

function closeAuth(): void {
  authModal.open = false
}

function openTool(next: ToolName): void {
  if (next === 'add') {
    if (tool.value === 'add') {
      tool.value = 'select'
      return
    }
    if (!requireLogin()) return
    tool.value = 'add'
    selectedId.value = null
    return
  }
  tool.value = next
}

function toLogicalPoint(clientX: number, clientY: number): { x: number; y: number } | null {
  const stage = stageRef.value
  if (!stage) return null
  const rect = stage.getBoundingClientRect()
  if (rect.width <= 0) return null
  return clientToLogical(clientX, clientY, rect)
}

function onStagePointerDown(event: PointerEvent): void {
  if (event.button !== 0) return
  // Only clicks on the blank canvas itself (not cards / UI / overlays) reach here.
  if (event.target !== stageRef.value) return
  if (compose.open || authModal.open) return
  if (tool.value === 'add') {
    if (!requireLogin()) return
    const point = toLogicalPoint(event.clientX, event.clientY)
    if (!point) return
    if (point.x < 0 || point.x > CANVAS_WIDTH || point.y < 0 || point.y > CANVAS_HEIGHT) return
    openComposeCreate(point.x, point.y)
    return
  }
  if (selectedId.value !== null) selectedId.value = null
}

function onCardPointerDown(cardId: string, event: PointerEvent): void {
  if (event.button !== 0) return
  if (tool.value !== 'hand') return
  const card = wall.cards.find((item) => item.id === cardId)
  if (!card) return
  if (!requireLogin()) return
  const me = auth.user
  if (!me) return
  if (card.author.id !== me.id) {
    toast.push('info', '只能拖动自己的评论')
    return
  }
  const point = toLogicalPoint(event.clientX, event.clientY)
  if (!point) return
  dragState = {
    cardId,
    pointerId: event.pointerId,
    offsetX: point.x - card.x,
    offsetY: point.y - card.y,
    originX: card.x,
    originY: card.y,
    startClientX: event.clientX,
    startClientY: event.clientY,
    moved: false,
  }
  draggingId.value = cardId
  selectedId.value = cardId
}

function onRootPointerMove(event: PointerEvent): void {
  if (!dragState || event.pointerId !== dragState.pointerId) return
  if (!dragState.moved) {
    const dx = event.clientX - dragState.startClientX
    const dy = event.clientY - dragState.startClientY
    if (Math.hypot(dx, dy) < 3) return
    dragState.moved = true
  }
  const state = dragState
  const card = wall.cards.find((item) => item.id === state.cardId)
  if (!card) return
  const point = toLogicalPoint(event.clientX, event.clientY)
  if (!point) return
  const next = clampCardPosition(
    point.x - state.offsetX,
    point.y - state.offsetY,
    estimateCardHeight(card.contentText),
  )
  wall.setLocalPosition(card.id, next.x, next.y)
}

async function onRootPointerUp(event: PointerEvent): Promise<void> {
  if (!dragState || event.pointerId !== dragState.pointerId) return
  const state = dragState
  dragState = null
  draggingId.value = null
  if (!state.moved) return
  const card = wall.cards.find((item) => item.id === state.cardId)
  const target = card ? { x: card.x, y: card.y } : { x: state.originX, y: state.originY }
  try {
    await wall.moveCard(state.cardId, target.x, target.y)
  } catch (err) {
    wall.setLocalPosition(state.cardId, state.originX, state.originY)
    toast.push('error', errorMessage(err))
  }
}

function onCardSelect(cardId: string): void {
  if (draggingId.value) return
  selectedId.value = cardId
}

function onCardDblClick(cardId: string): void {
  if (!auth.user) {
    openAuth('login')
    return
  }
  const card = wall.cards.find((item) => item.id === cardId)
  if (!card || card.author.id !== auth.user.id) return
  openComposeEdit(card)
}

function onCardEdit(cardId: string): void {
  if (!auth.user) {
    openAuth('login')
    return
  }
  const card = wall.cards.find((item) => item.id === cardId)
  if (!card || card.author.id !== auth.user.id) return
  openComposeEdit(card)
}

function openComposeCreate(x: number, y: number): void {
  compose.open = true
  compose.mode = 'create'
  compose.cardId = null
  compose.x = x
  compose.y = y
  compose.initialHtml = ''
  tool.value = 'select'
}

function openComposeEdit(card: Card): void {
  compose.open = true
  compose.mode = 'edit'
  compose.cardId = card.id
  compose.x = card.x
  compose.y = card.y
  compose.initialHtml = card.contentHtml
  tool.value = 'select'
}

function closeCompose(): void {
  if (composeSubmitting.value) return
  compose.open = false
}

function markEntering(cardId: string): void {
  const next = new Set(enteringIds.value)
  next.add(cardId)
  enteringIds.value = next
  window.setTimeout(() => {
    const after = new Set(enteringIds.value)
    after.delete(cardId)
    enteringIds.value = after
  }, 260)
}

async function submitCompose(html: string): Promise<void> {
  if (composeSubmitting.value) return
  composeSubmitting.value = true
  try {
    if (compose.mode === 'create') {
      const card = await wall.createCard(compose.x, compose.y, html)
      compose.open = false
      selectedId.value = card.id
      markEntering(card.id)
      toast.push('success', '发表成功！')
    } else if (compose.cardId) {
      await wall.updateCard(compose.cardId, html)
      compose.open = false
      toast.push('success', '修改已保存！')
    }
  } catch (err) {
    toast.push('error', errorMessage(err))
  } finally {
    composeSubmitting.value = false
  }
}

async function onCardLike(cardId: string): Promise<void> {
  if (!requireLogin()) return
  const card = wall.cards.find((item) => item.id === cardId)
  if (!card) return
  if (!auth.user || card.author.id === auth.user.id) return
  try {
    await wall.toggleLike(cardId)
  } catch (err) {
    toast.push('error', errorMessage(err))
  }
}

async function onLogout(): Promise<void> {
  try {
    await auth.logout()
    toast.push('success', '已退出登录')
  } catch (err) {
    toast.push('error', errorMessage(err))
  }
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  const tag = target.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || target.isContentEditable
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    if (compose.open || authModal.open) return
    if (tool.value === 'add') {
      tool.value = 'select'
      return
    }
    selectedId.value = null
    return
  }
  if (compose.open || authModal.open) return
  if (event.ctrlKey || event.metaKey || event.altKey) return
  if (isTypingTarget(event.target)) return
  const key = event.key.toLowerCase()
  if (key === 'n') {
    event.preventDefault()
    openTool('add')
  } else if (key === 'v') {
    tool.value = 'select'
  } else if (key === 'h') {
    tool.value = 'hand'
  }
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('pointermove', onRootPointerMove)
  window.addEventListener('pointerup', onRootPointerUp)
  window.addEventListener('pointercancel', onRootPointerUp)
  void auth.restore()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('pointermove', onRootPointerMove)
  window.removeEventListener('pointerup', onRootPointerUp)
  window.removeEventListener('pointercancel', onRootPointerUp)
  wall.disconnect()
})
</script>

<template>
  <div class="wall-root">
    <div
      ref="stageRef"
      class="stage"
      :class="`tool-${tool}`"
      :style="stageStyle"
      @pointerdown="onStagePointerDown"
    >
      <div class="cards-layer">
        <StickerCard
          v-for="card in wall.cards"
          :key="card.id"
          :card="card"
          :mine="!!auth.user && card.author.id === auth.user.id"
          :selected="selectedId === card.id"
          :dragging="draggingId === card.id"
          :entering="enteringIds.has(card.id)"
          :liked="wall.likedIds.has(card.id)"
          :hand-mode="tool === 'hand'"
          @select="onCardSelect"
          @edit="onCardEdit"
          @like="onCardLike"
          @pointerdown="onCardPointerDown"
          @dblclick="onCardDblClick"
        />
      </div>

      <div v-if="!wall.loading && wall.cards.length === 0 && tool !== 'add'" class="empty-hint">
        还没有建议，点击下方的 + 发表第一条想法
      </div>

      <SidebarNav :online-users="onlineUsers" @login="openAuth('login')" @logout="onLogout" />
      <TopInfo
        :total="wall.meta.total"
        :updated-at="wall.meta.updatedAt"
        :updated-label="wall.updatedLabel"
        :logged-in="!!auth.user"
        :connection="wall.connection"
        @login="openAuth('login')"
        @register="openAuth('register')"
      />
      <WallToolbar :tool="tool" :show-bubble="tool === 'add' && !compose.open" @select="openTool" />

      <div v-if="authModal.open" class="modal-layer" @pointerdown.self="closeAuth">
        <AuthModal :mode="authModal.mode" @close="closeAuth" />
      </div>
      <div v-if="compose.open" class="modal-layer" @pointerdown.self="closeCompose">
        <ComposeModal
          :mode="compose.mode"
          :initial-html="compose.initialHtml"
          :submitting="composeSubmitting"
          @close="closeCompose"
          @submit="submitCompose"
        />
      </div>

      <ToastHost />
    </div>
  </div>
</template>

<style scoped>
.wall-root {
  position: fixed;
  inset: 0;
  overflow: hidden;
  background: var(--color-frame);
}
.stage {
  position: absolute;
  left: 0;
  top: 0;
  width: 1820px;
  height: 1010px;
  background-color: var(--color-page);
  background-image: radial-gradient(#e7e7ec 1.3px, transparent 1.4px);
  background-size: 24px 24px;
  transform-origin: 0 0;
  overflow: hidden;
  user-select: none;
  font-family: var(--font-ui);
}
.stage.tool-add {
  cursor: crosshair;
}
.stage.tool-hand {
  cursor: grab;
}
.cards-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 10;
}
.empty-hint {
  position: absolute;
  left: 50%;
  top: 46%;
  transform: translate(-50%, -50%);
  font-size: 18px;
  line-height: 26px;
  color: var(--text-placeholder);
  pointer-events: none;
  white-space: nowrap;
  z-index: 5;
}
.modal-layer {
  position: absolute;
  inset: 0;
  z-index: 60;
  background: var(--color-mask);
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
