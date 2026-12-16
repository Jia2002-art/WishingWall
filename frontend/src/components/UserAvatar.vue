<script setup lang="ts">
import { computed } from 'vue'

import { letterAvatarChar, letterAvatarColor } from '../lib/content'

interface AvatarUser {
  nickname: string
  avatarType: string
  avatarValue: string
  avatarUrl: string | null
}

const props = withDefaults(defineProps<{ user: AvatarUser; size?: number }>(), { size: 36 })

const showImage = computed(() => props.user.avatarType === 'image' && !!props.user.avatarUrl)

const letterStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  fontSize: `${Math.round(props.size * 0.39)}px`,
  backgroundColor: letterAvatarColor(props.user.avatarValue),
}))

const imgStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
}))
</script>

<template>
  <img
    v-if="showImage"
    class="avatar avatar-image"
    :src="user.avatarUrl ?? undefined"
    :alt="`${user.nickname} 的头像`"
    :style="imgStyle"
    draggable="false"
  />
  <span v-else class="avatar avatar-letter" :style="letterStyle" aria-hidden="true">
    {{ letterAvatarChar(user.nickname) }}
  </span>
</template>

<style scoped>
.avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  border-radius: 50%;
  overflow: hidden;
  user-select: none;
}
.avatar-image {
  object-fit: cover;
  background: #f5f6fa;
}
.avatar-letter {
  color: #fff;
  font-weight: 500;
  line-height: 1;
}
</style>
