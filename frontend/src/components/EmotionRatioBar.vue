<script setup lang="ts">
import { computed } from 'vue'

import { emotionLabel } from '../lib/content'
import {
  EMOTION_ORDER,
  RATIO_BAR_WIDTH,
  RATIO_LABEL_MIN_PX,
  type EmotionShares,
} from '../lib/emotion'
import type { Emotion } from '../types'

const props = defineProps<{
  shares: EmotionShares
}>()

const SEGMENT_COLORS: Record<Emotion, string> = {
  positive: 'var(--bar-positive)',
  neutral: 'var(--bar-neutral)',
  negative: 'var(--bar-negative)',
}

const segments = computed(() =>
  EMOTION_ORDER.map((emotion) => {
    const percent = props.shares.percents[emotion]
    const count = props.shares.counts[emotion]
    const label = emotionLabel(emotion)
    return {
      emotion,
      percent,
      count,
      label,
      color: SEGMENT_COLORS[emotion],
      showLabel: (percent / 100) * RATIO_BAR_WIDTH >= RATIO_LABEL_MIN_PX && percent > 0,
      tooltip: `${label} ${percent}%（${count} 条）`,
    }
  }).filter((segment) => segment.percent > 0),
)

const isEmpty = computed(() => props.shares.total === 0)
</script>

<template>
  <div class="emotion-bar-wrap">
    <div
      class="emotion-bar"
      :class="{ empty: isEmpty }"
      role="img"
      :aria-label="isEmpty ? '暂无反馈' : segments.map((s) => s.tooltip).join('，')"
      :title="isEmpty ? '暂无反馈' : '情绪占比'"
    >
      <template v-if="isEmpty">
        <div class="bar-empty">暂无反馈</div>
      </template>
      <template v-else>
        <div
          v-for="segment in segments"
          :key="segment.emotion"
          class="bar-seg"
          :class="`seg-${segment.emotion}`"
          :style="{ width: `${segment.percent}%`, backgroundColor: segment.color }"
          :title="segment.tooltip"
          :data-emotion="segment.emotion"
          :data-percent="segment.percent"
        >
          <span v-if="segment.showLabel" class="bar-label">{{ segment.label }} {{ segment.percent }}%</span>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.emotion-bar-wrap {
  position: absolute;
  left: 50%;
  top: 68px;
  transform: translateX(-50%);
  z-index: 30;
  pointer-events: none;
}
.emotion-bar {
  width: 440px; /* must match RATIO_BAR_WIDTH */
  height: 24px;
  border-radius: 999px;
  overflow: hidden;
  display: flex;
  background: #e9eaef;
  box-shadow: 0 1px 4px rgba(0, 3, 17, 0.06);
  pointer-events: auto;
  box-sizing: border-box;
}
.bar-seg {
  height: 100%;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  transition: width 280ms cubic-bezier(0.2, 0.7, 0.3, 1), background-color 240ms ease;
}
.bar-label {
  padding: 0 8px;
  font-size: 12px;
  line-height: 24px;
  font-weight: 500;
  color: #fff;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
  user-select: none;
  text-shadow: 0 1px 1px rgba(0, 0, 0, 0.12);
}
.bar-empty {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  line-height: 24px;
  color: #fff;
  background: var(--bar-neutral);
  user-select: none;
}
</style>
