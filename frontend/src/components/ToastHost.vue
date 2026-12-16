<script setup lang="ts">
import { useToastStore } from '../stores/toast'
import AppIcon from './AppIcon.vue'

const toast = useToastStore()

function iconName(kind: string): string {
  if (kind === 'error') return 'toast-error'
  if (kind === 'success') return 'toast-success'
  return 'toast-info'
}
</script>

<template>
  <div class="toast-layer" aria-live="polite">
    <TransitionGroup name="toast">
      <div
        v-for="item in toast.items"
        :key="item.id"
        class="toast"
        :class="`toast-${item.kind}`"
        :role="item.kind === 'error' ? 'alert' : 'status'"
        aria-atomic="true"
      >
        <AppIcon :name="iconName(item.kind)" :size="20" class="toast-icon" />
        <span class="toast-text">{{ item.message }}</span>
      </div>
    </TransitionGroup>
  </div>
</template>

<style scoped>
.toast-layer {
  position: absolute;
  left: 0;
  right: 0;
  /* Below the overview bar (68..92 logical px) so toasts never cover its labels. */
  top: 100px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  pointer-events: none;
  z-index: 80;
}
.toast {
  height: 44px;
  padding: 0 20px 0 12px;
  border-radius: 22px;
  background: #fff;
  border: 0.5px solid var(--color-line);
  box-shadow: var(--shadow-float);
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: var(--text-title);
  white-space: nowrap;
}
.toast-error .toast-icon {
  color: var(--color-danger);
}
.toast-success .toast-icon {
  color: var(--color-success);
}
.toast-info .toast-icon {
  color: var(--color-primary);
}
.toast-enter-active,
.toast-leave-active {
  transition: opacity 180ms ease, transform 180ms ease;
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}
</style>
