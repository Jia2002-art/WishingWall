<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import { errorMessage } from '../api/http'
import AuthModal from '../components/AuthModal.vue'
import ComposeModal from '../components/ComposeModal.vue'
import EmotionRatioBar from '../components/EmotionRatioBar.vue'
import ProfileModal from '../components/ProfileModal.vue'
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
import {
  ORGANIZE_BOTTOM_PADDING,
  ORGANIZE_TOP_MARGIN,
  computeEmotionShares,
  organizeLayout,
} from '../lib/emotion'
import { useAuthStore } from '../stores/auth'
import { isSessionExpiredError, pinSelfFirst, presenceToUser, watchHiddenGrace } from '../lib/realtime'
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
/** Smart-organise is a purely derived client-side view; it never writes to storage. */
const organized = ref(false)
const selectedId = ref<string | null>(null)
const draggingId = ref<string | null>(null)
const enteringIds = ref<Set<string>>(new Set())

const authModal = reactive<{ open: boolean; mode: 'login' | 'register' }>({
  open: false,
  mode: 'login',
})
const profileOpen = ref(false)
const compose = reactive({
  open: false,
  mode: 'create' as 'create' | 'edit',
  cardId: null as string | null,
  x: 0,
  y: 0,
  initialHtml: '',
})
const composeSubmitting = ref(false)

const onlineUsers = computed<User[]>(() =>
  pinSelfFirst(wall.online.map(presenceToUser), auth.user?.id),
)
const emotionShares = computed(() => computeEmotionShares(wall.cards))
const organizeSlots = computed(() => (organized.value ? organizeLayout(wall.cards) : null))
/** Vertical pan offset (logical px) for columns taller than the canvas in organise view. */
const organizeScroll = ref(0)
const organizeMaxScroll = computed(() => {
  const slots = organizeSlots.value
  if (!slots || slots.size === 0) return 0
  let maxBottom = 0
  for (const slot of slots.values()) {
    maxBottom = Math.max(maxBottom, slot.y + slot.height / 2)
  }
  return Math.max(0, maxBottom + ORGANIZE_BOTTOM_PADDING - (CANVAS_HEIGHT - 12))
})
const cardsLayerStyle = computed(() =>
  organized.value && organizeScroll.value > 0
    ? { transform: `translateY(-${organizeScroll.value}px)` }
    : {},
)

watch(organizeMaxScroll, (max) => {
  if (organizeScroll.value > max) organizeScroll.value = max
})

function revealOrganizeCard(cardId: string): void {
  if (!organized.value) return
  const slot = organizeSlots.value?.get(cardId)
  if (!slot) return
  const top = slot.y - slot.height / 2
  const bottom = slot.y + slot.height / 2
  let offset = organizeScroll.value
  const visibleTop = ORGANIZE_TOP_MARGIN
  const visibleBottom = CANVAS_HEIGHT - 12
  if (bottom - offset > visibleBottom) offset = bottom - visibleBottom
  if (top - offset < visibleTop) offset = top - visibleTop
  organizeScroll.value = Math.min(Math.max(offset, 0), organizeMaxScroll.value)
}

function onOrganizeWheel(event: WheelEvent): void {
  if (!organized.value) return
  if (organizeMaxScroll.value <= 0) return
  event.preventDefault()
  const scale = fit.value.scale || 1
  const next = organizeScroll.value + event.deltaY / scale
  organizeScroll.value = Math.min(Math.max(next, 0), organizeMaxScroll.value)
}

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

// True while the socket was released because the tab stayed hidden past the
// grace period; the visibility handler resumes it (with a fresh snapshot).
let pausedForHidden = false

// The realtime stream is authenticated by the session cookie, so every identity
// change (initial restore / login / register / logout) reopens it to get a fresh
// snapshot (likedCardIds, presence) for the new viewer.
watch(
  () => [auth.ready, auth.user?.id] as const,
  ([ready]) => {
    if (!ready) return
    // A hidden-paused tab resumes with whatever identity is current on return.
    if (pausedForHidden) return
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

/**
 * Shared write-failure handling. If the server says the session is no longer
 * valid (expired or logged out in another tab), drop the stale local identity
 * (which reconnects the socket as a guest) and prompt to sign in again.
 */
async function handleWriteError(err: unknown): Promise<void> {
  if (isSessionExpiredError(err)) {
    toast.push('error', '登录已失效，请重新登录')
    await auth.restore()
    // Keep an open compose draft underneath the login dialog, then let the
    // user re-submit once signed back in.
    authModal.mode = 'login'
    authModal.open = true
    return
  }
  toast.push('error', errorMessage(err))
}

function openAuth(mode: 'login' | 'register'): void {
  authModal.mode = mode
  authModal.open = true
  compose.open = false
}

function closeAuth(): void {
  authModal.open = false
}

function openProfile(): void {
  if (!auth.user) {
    openAuth('login')
    return
  }
  profileOpen.value = true
}

function closeProfile(): void {
  profileOpen.value = false
}

async function onProfileExpired(): Promise<void> {
  profileOpen.value = false
  toast.push('error', '登录已失效，请重新登录')
  await auth.restore()
  authModal.mode = 'login'
  authModal.open = true
}

function toggleOrganize(): void {
  organized.value = !organized.value
  organizeScroll.value = 0
  if (organized.value && tool.value === 'hand') {
    tool.value = 'select'
  }
}

function openTool(next: ToolName): void {
  if (next === 'hand' && organized.value) {
    toast.push('info', '智能整理视图下不能拖动卡片')
    return
  }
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
  if (organized.value) return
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
    await handleWriteError(err)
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
      void nextTick(() => revealOrganizeCard(card.id))
    } else if (compose.cardId) {
      const editedId = compose.cardId
      await wall.updateCard(editedId, html)
      compose.open = false
      toast.push('success', '修改已保存！')
      void nextTick(() => revealOrganizeCard(editedId))
    }
  } catch (err) {
    await handleWriteError(err)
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
    await handleWriteError(err)
  }
}

async function onLogout(): Promise<void> {
  profileOpen.value = false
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
    if (compose.open || authModal.open || profileOpen.value) return
    if (tool.value === 'add') {
      tool.value = 'select'
      return
    }
    selectedId.value = null
    return
  }
  if (compose.open || authModal.open || profileOpen.value) return
  if (event.ctrlKey || event.metaKey || event.altKey) return
  if (isTypingTarget(event.target)) return
  const key = event.key.toLowerCase()
  if (key === 'n') {
    event.preventDefault()
    openTool('add')
  } else if (key === 'v') {
    tool.value = 'select'
  } else if (key === 'h') {
    openTool('hand')
  }
}

let stopHiddenGrace: (() => void) | null = null

onMounted(() => {
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('pointermove', onRootPointerMove)
  window.addEventListener('pointerup', onRootPointerUp)
  window.addEventListener('pointercancel', onRootPointerUp)
  stopHiddenGrace = watchHiddenGrace(
    () => {
      pausedForHidden = true
      wall.disconnect()
    },
    () => {
      pausedForHidden = false
      wall.reconnect()
    },
  )
  void auth.restore()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('pointermove', onRootPointerMove)
  window.removeEventListener('pointerup', onRootPointerUp)
  window.removeEventListener('pointercancel', onRootPointerUp)
  stopHiddenGrace?.()
  stopHiddenGrace = null
  wall.disconnect()
})
</script>

<template>
  <div class="wall-root">
    <div
      ref="stageRef"
      class="stage"
      :class="[`tool-${tool}`, { organized }]"
      :style="stageStyle"
      @pointerdown="onStagePointerDown"
      @wheel="onOrganizeWheel"
    >
      <div class="cards-layer" :style="cardsLayerStyle">
        <StickerCard
          v-for="card in wall.cards"
          :key="card.id"
          :card="card"
          :mine="!!auth.user && card.author.id === auth.user.id"
          :selected="selectedId === card.id"
          :dragging="draggingId === card.id"
          :entering="enteringIds.has(card.id)"
          :liked="wall.likedIds.has(card.id)"
          :hand-mode="tool === 'hand' && !organized"
          :layout="organizeSlots?.get(card.id) ?? null"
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

      <SidebarNav
        :online-users="onlineUsers"
        @login="openAuth('login')"
        @logout="onLogout"
        @edit-profile="openProfile"
      />
      <TopInfo
        :total="wall.meta.total"
        :updated-at="wall.meta.updatedAt"
        :updated-label="wall.updatedLabel"
        :logged-in="!!auth.user"
        :connection="wall.connection"
        @login="openAuth('login')"
        @register="openAuth('register')"
      />
      <EmotionRatioBar :shares="emotionShares" />
      <WallToolbar
        :tool="tool"
        :show-bubble="tool === 'add' && !compose.open"
        :organized="organized"
        @select="openTool"
        @organize="toggleOrganize"
      />

      <div
        v-if="authModal.open"
        class="modal-layer"
        :class="{ 'above-compose': compose.open }"
        @pointerdown.self="closeAuth"
      >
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
      <div v-if="profileOpen && auth.user" class="modal-layer" @pointerdown.self="closeProfile">
        <ProfileModal @close="closeProfile" @expired="onProfileExpired" />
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
  transition: transform 180ms ease;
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
.modal-layer.above-compose {
  z-index: 70;
}
</style>
