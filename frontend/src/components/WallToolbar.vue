<script setup lang="ts">
import type { ToolName } from '../types'
import AppIcon from './AppIcon.vue'

defineProps<{
  tool: ToolName
  showBubble: boolean
  organized: boolean
}>()

const emit = defineEmits<{
  select: [tool: ToolName]
  organize: []
}>()
</script>

<template>
  <div class="toolbar-wrap">
    <div v-if="showBubble" class="add-bubble" role="tooltip">
      发表建议
      <span class="bubble-arrow" />
    </div>

    <div class="toolbar" role="toolbar" aria-label="画布工具">
      <button
        type="button"
        class="tool-btn"
        :class="{ active: tool === 'add' }"
        title="添加评论 (N)"
        aria-label="添加评论"
        :aria-pressed="tool === 'add'"
        @click.stop="emit('select', 'add')"
      >
        <AppIcon name="plus" :size="24" />
      </button>
      <button
        type="button"
        class="tool-btn small"
        :class="{ active: tool === 'select' }"
        title="选择 (V)"
        aria-label="选择"
        :aria-pressed="tool === 'select'"
        @click.stop="emit('select', 'select')"
      >
        <AppIcon name="cursor" :size="24" />
      </button>
      <button
        type="button"
        class="tool-btn small"
        :class="{ active: tool === 'hand' }"
        title="拖动卡片 (H)"
        aria-label="拖动卡片"
        :aria-pressed="tool === 'hand'"
        @click.stop="emit('select', 'hand')"
      >
        <AppIcon name="hand" :size="24" />
      </button>
    </div>

    <button
      type="button"
      class="organize-btn"
      :class="{ active: organized }"
      :aria-pressed="organized"
      :title="organized ? '恢复原始布局与坐标' : '按情绪分三列整理卡片'"
      @click.stop="emit('organize')"
    >
      <AppIcon :name="organized ? 'restore' : 'sparkle'" :size="18" />
      <span>{{ organized ? '恢复布局' : '智能整理' }}</span>
    </button>
  </div>
</template>

<style scoped>
.toolbar-wrap {
  position: absolute;
  left: 824px;
  top: 872px;
  width: 352px;
  height: 96px;
  z-index: 30;
  pointer-events: none;
}
.toolbar {
  position: absolute;
  left: 0;
  top: 36px;
  width: 172px;
  height: 60px;
  background: #fff;
  border-radius: 16px;
  box-shadow: var(--shadow-float);
  display: flex;
  align-items: center;
  padding: 0 12px;
  gap: 20px;
  pointer-events: auto;
  box-sizing: border-box;
}
.tool-btn {
  width: 36px;
  height: 36px;
  border-radius: 12px;
  border: 0;
  padding: 0;
  background: #fff;
  color: var(--text-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}
.tool-btn.small {
  border-radius: 8px;
}
.tool-btn:hover:not(.active) {
  background: var(--color-hover);
}
.tool-btn.active {
  background: var(--color-primary);
  color: #fff;
}
.add-bubble {
  position: absolute;
  left: -10px;
  top: 0;
  width: 80px;
  height: 36px;
  background: #fff;
  border-radius: 8px;
  box-shadow: var(--shadow-float);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  color: var(--text-primary);
  pointer-events: auto;
}
.organize-btn {
  position: absolute;
  left: 188px;
  top: 36px;
  width: 164px;
  height: 60px;
  padding: 0 20px;
  border: 0;
  border-radius: 999px;
  background: var(--color-black);
  color: #fff;
  font-size: 16px;
  line-height: 22px;
  font-weight: 500;
  font-family: inherit;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
  pointer-events: auto;
  white-space: nowrap;
  box-shadow: var(--shadow-float);
  transition: background-color 160ms ease, color 160ms ease, transform 120ms ease;
}
.organize-btn:hover {
  background: var(--color-black-hover);
}
.organize-btn:active {
  transform: scale(0.98);
}
.organize-btn.active {
  background: var(--color-primary);
  color: #fff;
}
.organize-btn.active:hover {
  background: var(--color-primary-hover);
}
.bubble-arrow {
  position: absolute;
  left: 28px;
  top: 36px;
  width: 0;
  height: 0;
  border-left: 12px solid transparent;
  border-right: 12px solid transparent;
  border-top: 7px solid #fff;
  filter: drop-shadow(0 2px 1px rgba(0, 0, 0, 0.06));
}
</style>
