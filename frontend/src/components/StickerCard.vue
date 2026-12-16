<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'

import { emotionLabel, tapeColorFor } from '../lib/content'
import { formatDateTime } from '../lib/format'
import { sanitizeHtml } from '../lib/sanitize'
import type { OrganizeSlot } from '../lib/emotion'
import type { Card } from '../types'
import AppIcon from './AppIcon.vue'
import UserAvatar from './UserAvatar.vue'

const props = defineProps<{
  card: Card
  mine: boolean
  selected: boolean
  dragging: boolean
  entering: boolean
  liked: boolean
  handMode: boolean
  /** Derived position override for the smart-organise view (null = real layout). */
  layout?: OrganizeSlot | null
}>()

const emit = defineEmits<{
  select: [id: string]
  edit: [id: string]
  like: [id: string]
  pointerdown: [id: string, event: PointerEvent]
  dblclick: [id: string]
}>()

const safeHtml = computed(() => sanitizeHtml(props.card.contentHtml))
const tapeColor = computed(() => tapeColorFor(props.card.id))
const formattedTime = computed(() => formatDateTime(props.card.createdAt))
const cardAriaLabel = computed(() => {
  const text = props.card.contentText
  const snippet = text.length > 60 ? `${text.slice(0, 60)}…` : text
  return `${props.card.author.nickname} 的想法：${snippet}${props.selected ? '（已选中）' : ''}`
})

const stickerStyle = computed(() => {
  const x = props.layout ? props.layout.x : props.card.x
  const y = props.layout ? props.layout.y : props.card.y
  const rotation = props.layout ? props.layout.rotation : props.card.rotation
  return {
    transform: `translate(calc(-50% + ${x}px), calc(-50% + ${y}px)) rotate(${rotation}deg)`,
  }
})

const contentRef = ref<HTMLElement | null>(null)
const expanded = ref(false)
const canExpand = ref(false)

function measure(): void {
  const el = contentRef.value
  if (!el || expanded.value) return
  canExpand.value = el.scrollHeight > el.clientHeight + 1
}

function toggleExpand(): void {
  expanded.value = !expanded.value
  if (!expanded.value) void nextTick(measure)
}

watch(
  () => props.card.contentHtml,
  () => {
    expanded.value = false
    void nextTick(measure)
  },
)

onMounted(() => {
  void nextTick(measure)
  if (typeof document !== 'undefined' && 'fonts' in document) {
    void document.fonts.ready.then(() => measure())
  }
})

function onPointerDown(event: PointerEvent): void {
  if (event.button !== 0) return
  emit('pointerdown', props.card.id, event)
}

function onCardKeydown(event: KeyboardEvent): void {
  // Only act when the card itself is focused; inner buttons keep their own keys.
  if (event.target !== event.currentTarget) return
  const isSpace = event.key === ' ' || event.key === 'Spacebar'
  if (event.key !== 'Enter' && !isSpace) return
  event.preventDefault()
  event.stopPropagation()
  if (!isSpace && props.mine && props.selected) {
    emit('edit', props.card.id)
    return
  }
  emit('select', props.card.id)
}

function likeTitle(): string {
  if (props.mine) return '不能给自己点赞'
  return props.liked ? '取消点赞' : '点赞'
}
</script>

<template>
  <div
    class="sticker"
    :class="[
      `emotion-${card.emotion}`,
      { selected, dragging, entering, mine, hand: handMode, liked },
    ]"
    :style="stickerStyle"
    :data-card-id="card.id"
    role="article"
    tabindex="0"
    :aria-label="cardAriaLabel"
    @pointerdown.stop="onPointerDown"
    @click.stop="emit('select', card.id)"
    @dblclick.stop="emit('dblclick', card.id)"
    @keydown="onCardKeydown"
  >
    <div class="card-body">
      <div class="tape" :style="{ backgroundColor: tapeColor }" aria-hidden="true" />

      <span v-if="selected" class="emotion-tag">{{ emotionLabel(card.emotion) }}</span>

      <button
        v-if="mine && selected"
        type="button"
        class="edit-btn"
        @pointerdown.stop
        @click.stop="emit('edit', card.id)"
      >
        编辑
      </button>

      <div class="content-wrap">
        <div ref="contentRef" class="content" :class="{ clamped: !expanded }" v-html="safeHtml" />
        <button
          v-if="canExpand"
          type="button"
          class="expand-btn"
          @pointerdown.stop
          @click.stop="toggleExpand"
        >
          {{ expanded ? '收起' : '展开' }}
        </button>
      </div>

      <div class="footer">
        <UserAvatar :user="card.author" :size="30" />
        <div class="author-meta">
          <div class="author-name">{{ card.author.nickname }}</div>
          <div class="author-time">{{ formattedTime }}</div>
        </div>
        <button
          type="button"
          class="like-btn"
          :class="{ liked, disabled: mine }"
          :disabled="mine"
          :title="likeTitle()"
          :aria-label="likeTitle()"
          :aria-pressed="liked"
          @pointerdown.stop
          @click.stop="emit('like', card.id)"
        >
          <AppIcon :name="liked ? 'heart-filled' : 'heart'" :size="16" />
          <span v-if="card.likeCount > 0" class="like-count">{{ card.likeCount }}</span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sticker {
  position: absolute;
  left: 0;
  top: 0;
  width: 300px;
  pointer-events: auto;
  user-select: none;
  transition: transform 220ms cubic-bezier(0.2, 0.7, 0.3, 1);
  will-change: transform;
}
.sticker.entering {
  animation: sticker-pop 190ms ease-out;
}
.sticker.selected {
  /* Selected cards jump above their siblings so nothing hides them. */
  z-index: 15;
}
.sticker:focus {
  outline: none;
}
.sticker:focus-visible .card-body {
  box-shadow: 0 0 0 3px rgba(22, 119, 255, 0.55), var(--shadow-card);
}
.edit-btn:focus-visible,
.expand-btn:focus-visible,
.like-btn:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: 6px;
}
.sticker.dragging {
  transition: none;
  z-index: 20;
}
@keyframes sticker-pop {
  0% {
    opacity: 0;
    scale: 0.92;
  }
  100% {
    opacity: 1;
    scale: 1;
  }
}
.sticker.emotion-positive {
  --card-bg: var(--emotion-positive);
}
.sticker.emotion-neutral {
  --card-bg: var(--emotion-neutral);
}
.sticker.emotion-negative {
  --card-bg: var(--emotion-negative);
}
.card-body {
  position: relative;
  box-sizing: border-box;
  width: 300px;
  padding: 24px;
  border-radius: var(--radius-card);
  background: var(--card-bg);
  box-shadow: var(--shadow-card);
  color: #000;
  transition: background-color 240ms ease, box-shadow 160ms ease;
}
.sticker.selected .card-body {
  box-shadow: 0 0 0 2px rgba(22, 119, 255, 0.55), var(--shadow-card);
}
.tape {
  position: absolute;
  left: 45px;
  top: 10px;
  width: 60px;
  height: 16px;
  border-radius: 3px;
  transform: rotate(-18deg);
  pointer-events: none;
}
.emotion-tag {
  position: absolute;
  top: 12px;
  right: 14px;
  height: 24px;
  padding: 0 9px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.86);
  color: var(--text-body-2);
  font-size: 12px;
  line-height: 24px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
  pointer-events: none;
  user-select: none;
}
.edit-btn {
  position: absolute;
  top: 12px;
  right: 16px;
  height: 24px;
  padding: 0 10px;
  border: 0;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.88);
  color: var(--text-primary);
  font-size: 12px;
  line-height: 24px;
  cursor: pointer;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.08);
}
.edit-btn:hover {
  background: #fff;
}
.sticker.mine.selected .edit-btn {
  right: 70px;
}
.content {
  font-size: 14px;
  line-height: 22px;
  color: #000;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.content.clamped {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 10;
  overflow: hidden;
}
.content :deep(b) {
  font-weight: 700;
}
.content :deep(i) {
  font-style: italic;
}
.content :deep(u) {
  text-decoration: underline;
}
.content :deep(s) {
  text-decoration: line-through;
}
.content :deep(ul) {
  margin: 0;
  padding-left: 20px;
  list-style: disc;
}
.content :deep(ol) {
  margin: 0;
  padding-left: 20px;
  list-style: decimal;
}
.content :deep(li) {
  margin: 0;
  padding: 0;
}
.expand-btn {
  margin-top: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary);
  font-size: 12px;
  line-height: 16px;
  cursor: pointer;
}
.expand-btn:hover {
  text-decoration: underline;
}
.footer {
  display: flex;
  align-items: center;
  height: 30px;
  margin-top: 16px;
}
.author-meta {
  flex: 1;
  min-width: 0;
  margin-left: 8px;
  margin-right: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.author-name {
  font-size: 12px;
  line-height: 12px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.author-time {
  font-size: 12px;
  line-height: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.like-btn {
  margin-left: auto;
  height: 24px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-like);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  flex: none;
  transition: transform 120ms ease;
}
.like-btn:hover:not(.disabled) {
  transform: scale(1.08);
}
.like-btn.disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.like-count {
  font-size: 16px;
  line-height: 16px;
  font-weight: 400;
  font-variant-numeric: tabular-nums;
}
.like-btn.liked .like-count {
  font-weight: 600;
}
.sticker.hand.mine .card-body {
  cursor: grab;
}
.sticker.hand.mine.dragging .card-body {
  cursor: grabbing;
}
.sticker.hand:not(.mine) .card-body {
  cursor: not-allowed;
}
</style>
