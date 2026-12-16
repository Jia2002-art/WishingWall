<script setup lang="ts">
import { computed } from 'vue'

import { formatDateTime } from '../lib/format'
import type { RealtimeStatus } from '../types'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  total: number
  updatedAt: string | null
  updatedLabel: string
  loggedIn: boolean
  connection: RealtimeStatus
}>()

const emit = defineEmits<{
  login: []
  register: []
}>()

const timeText = computed(() => formatDateTime(props.updatedAt))

const syncText = computed(() => {
  if (props.connection === 'offline') return '连接已断开，正在重连…'
  if (props.connection === 'connecting') return '连接中…'
  return timeText.value ? `${timeText.value} ${props.updatedLabel}` : props.updatedLabel
})
</script>

<template>
  <header class="top-info">
    <div class="counter" aria-live="polite">
      <span class="counter-label">共反馈</span>
      <strong class="counter-num">{{ total }}</strong>
      <span class="counter-label">条建议</span>
    </div>

    <div v-if="loggedIn" class="sync-info" :class="{ offline: connection !== 'online' }">
      <AppIcon name="cloud" :size="18" />
      <span>{{ syncText }}</span>
    </div>

    <template v-else>
      <div v-if="connection !== 'online'" class="sync-info guest-offline" :class="{ offline: true }">
        <AppIcon name="cloud" :size="18" />
        <span>{{ syncText }}</span>
      </div>
      <div class="auth-actions">
        <button type="button" class="btn-outline" @click.stop="emit('register')">注册</button>
        <button type="button" class="btn-black" @click.stop="emit('login')">
          <AppIcon name="login" :size="18" />
          <span>登录</span>
        </button>
      </div>
    </template>
  </header>
</template>

<style scoped>
.top-info {
  position: absolute;
  left: 0;
  right: 0;
  top: 0;
  height: 72px;
  z-index: 30;
  pointer-events: none;
}
.counter {
  position: absolute;
  left: 50%;
  top: 24px;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--text-secondary);
  white-space: nowrap;
}
.counter-label {
  font-size: 22px;
  line-height: 22px;
  font-weight: 400;
}
.counter-num {
  font-size: 36px;
  line-height: 36px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.sync-info {
  position: absolute;
  top: 16px;
  right: 16px;
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--text-placeholder);
  font-size: 14px;
  line-height: 18px;
  white-space: nowrap;
}
.sync-info :deep(.app-icon) {
  color: var(--text-placeholder);
}
.sync-info.offline,
.sync-info.offline :deep(.app-icon) {
  color: var(--color-danger);
}
.sync-info.guest-offline {
  right: 236px;
  pointer-events: none;
}
.auth-actions {
  position: absolute;
  top: 20px;
  right: 20px;
  display: flex;
  gap: 8px;
  pointer-events: auto;
}
.btn-outline,
.btn-black {
  width: 100px;
  height: 40px;
  border-radius: 12px;
  font-size: 16px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  transition: background-color 120ms ease;
}
.btn-outline {
  border: 1px solid #e3e3e4;
  background: #fff;
  color: var(--text-primary);
}
.btn-outline:hover {
  background: var(--color-hover);
}
.btn-black {
  border: 0;
  background: var(--color-black);
  color: #fff;
}
.btn-black:hover {
  background: var(--color-black-hover);
}
</style>
