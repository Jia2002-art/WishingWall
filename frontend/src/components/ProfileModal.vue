<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import { ApiError, errorMessage } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import { useWallStore } from '../stores/wall'
import AppIcon from './AppIcon.vue'
import UserAvatar from './UserAvatar.vue'

const MAX_AVATAR_BYTES = 2 * 1024 * 1024
const ACCEPTED_TYPES = ['image/png', 'image/jpeg', 'image/webp']

const emit = defineEmits<{
  close: []
  expired: []
}>()

const auth = useAuthStore()
const wall = useWallStore()
const toast = useToastStore()

const nickname = ref(auth.user?.nickname ?? '')
const busy = ref(false)
const pendingFile = ref<File | null>(null)
const previewUrl = ref<string | null>(null)
const nicknameInput = ref<HTMLInputElement | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
let lastFocused: HTMLElement | null = null

const trimmedNickname = computed(() => nickname.value.trim())
const nicknameValid = computed(() => {
  const n = trimmedNickname.value.length
  return n >= 1 && n <= 20
})
const dirty = computed(
  () => trimmedNickname.value !== (auth.user?.nickname ?? '') || pendingFile.value !== null,
)
const canSave = computed(() => dirty.value && nicknameValid.value && !busy.value)
const canReset = computed(
  () => !!auth.user && (auth.user.avatarType === 'image' || pendingFile.value !== null),
)

function revokePreview(): void {
  if (previewUrl.value) {
    if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
      URL.revokeObjectURL(previewUrl.value)
    }
    previewUrl.value = null
  }
}

function clearPendingFile(): void {
  pendingFile.value = null
  revokePreview()
}

function pickFile(): void {
  fileInput.value?.click()
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0] ?? null
  // Reset so picking the same file again still fires `change`.
  input.value = ''
  if (!file) return
  if (!ACCEPTED_TYPES.includes(file.type)) {
    toast.push('error', '仅支持 PNG、JPG、WebP 格式的图片')
    return
  }
  if (file.size > MAX_AVATAR_BYTES) {
    toast.push('error', '图片大小不能超过 2MB')
    return
  }
  clearPendingFile()
  pendingFile.value = file
  if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    previewUrl.value = URL.createObjectURL(file)
  }
}

function handleError(err: unknown): void {
  if (err instanceof ApiError && err.status === 401) {
    emit('expired')
    return
  }
  toast.push('error', errorMessage(err))
}

async function onResetAvatar(): Promise<void> {
  if (busy.value) return
  busy.value = true
  try {
    const updated = await auth.resetAvatar()
    wall.applyUserProfile(updated)
    clearPendingFile()
    toast.push('success', '已恢复默认头像')
  } catch (err) {
    handleError(err)
  } finally {
    busy.value = false
  }
}

async function onSave(): Promise<void> {
  if (busy.value || !auth.user) return
  if (!nicknameValid.value) {
    toast.push('error', '昵称长度需为 1–20 位')
    return
  }
  if (!dirty.value) return
  const nextName = trimmedNickname.value
  busy.value = true
  try {
    if (pendingFile.value) {
      const uploaded = await auth.uploadAvatar(pendingFile.value)
      wall.applyUserProfile(uploaded)
      clearPendingFile()
    }
    if (nextName !== auth.user.nickname) {
      const updated = await auth.updateNickname(nextName)
      wall.applyUserProfile(updated)
    }
    toast.push('success', '资料已更新')
    emit('close')
  } catch (err) {
    handleError(err)
  } finally {
    busy.value = false
  }
}

function onEscape(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || event.isComposing) return
  event.stopPropagation()
  if (!busy.value) emit('close')
}

onMounted(() => {
  if (typeof document !== 'undefined') {
    lastFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
  }
  window.addEventListener('keydown', onEscape)
  void nextTick(() => nicknameInput.value?.focus())
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEscape)
  revokePreview()
  if (lastFocused && lastFocused.isConnected) lastFocused.focus()
})
</script>

<template>
  <div class="profile-card" role="dialog" aria-modal="true" aria-label="编辑个人资料" @pointerdown.stop>
    <button
      type="button"
      class="icon-close"
      aria-label="关闭"
      :disabled="busy"
      @click="emit('close')"
    >
      <AppIcon name="close" :size="14" />
    </button>

    <h2 class="profile-heading">编辑个人资料</h2>

    <form class="profile-form" novalidate @submit.prevent="onSave">
      <div class="avatar-row">
        <div class="avatar-preview">
          <img
            v-if="previewUrl"
            class="avatar-preview-img"
            :src="previewUrl"
            alt="新头像预览"
            draggable="false"
          />
          <UserAvatar v-else-if="auth.user" :user="auth.user" :size="72" />
        </div>
        <div class="avatar-actions">
          <button type="button" class="upload-btn" :disabled="busy" @click="pickFile">选择图片</button>
          <input
            ref="fileInput"
            class="file-input"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            aria-label="选择头像图片"
            tabindex="-1"
            @change="onFileChange"
          />
          <button
            v-if="canReset"
            type="button"
            class="reset-link"
            :disabled="busy"
            @click="onResetAvatar"
          >
            恢复默认头像
          </button>
          <p class="avatar-hint">支持 PNG / JPG / WebP，不超过 2MB；方形图片效果最佳</p>
        </div>
      </div>

      <label class="field-label" for="profile-nickname">昵称</label>
      <input
        id="profile-nickname"
        ref="nicknameInput"
        v-model="nickname"
        class="profile-input"
        :class="{ invalid: !nicknameValid && nickname.length > 0 }"
        type="text"
        name="nickname"
        placeholder="1–20 个字符"
        autocomplete="nickname"
        maxlength="20"
        spellcheck="false"
      />
      <p class="field-hint" :class="{ error: !nicknameValid && nickname.length > 0 }">
        {{ nicknameValid || nickname.length === 0 ? '将显示在你的卡片和在线成员列表中' : '昵称长度需为 1–20 位' }}
      </p>

      <div class="profile-footer">
        <button type="button" class="btn-secondary" :disabled="busy" @click="emit('close')">
          取消
        </button>
        <button type="submit" class="btn-primary" :disabled="!canSave">
          {{ busy ? '保存中…' : '保存' }}
        </button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.profile-card {
  position: relative;
  width: 400px;
  padding: 24px;
  border-radius: var(--radius-modal);
  background: #fff;
  box-shadow: var(--shadow-float);
  box-sizing: border-box;
}
.icon-close {
  position: absolute;
  top: 19px;
  right: 19px;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.icon-close:hover {
  background: var(--color-hover);
}
.profile-heading {
  margin: 16px 0 0;
  font-size: 20px;
  line-height: 20px;
  font-weight: 500;
  color: var(--text-title);
}
.profile-form {
  margin-top: 24px;
  display: flex;
  flex-direction: column;
}
.avatar-row {
  display: flex;
  align-items: center;
  gap: 16px;
}
.avatar-preview {
  width: 72px;
  height: 72px;
  border-radius: 50%;
  overflow: hidden;
  flex: none;
  background: #f5f6fa;
}
.avatar-preview-img {
  width: 72px;
  height: 72px;
  object-fit: cover;
  display: block;
}
.avatar-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  min-width: 0;
}
.upload-btn {
  height: 32px;
  padding: 0 14px;
  border: 1px solid #e3e3e4;
  border-radius: 10px;
  background: #fff;
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
}
.upload-btn:hover:not(:disabled) {
  background: var(--color-hover);
}
.file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}
.reset-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 16px;
  cursor: pointer;
}
.reset-link:hover:not(:disabled) {
  color: var(--color-danger);
  text-decoration: underline;
}
.avatar-hint {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-secondary);
}
.field-label {
  margin-top: 20px;
  margin-bottom: 8px;
  font-size: 13px;
  line-height: 18px;
  color: var(--text-body-2);
}
.profile-input {
  width: 100%;
  height: 48px;
  padding: 0 16px;
  border-radius: var(--radius-input);
  border: 1px solid #e3e3e4;
  background: #fff;
  font-size: 16px;
  line-height: 16px;
  color: var(--text-primary);
  outline: none;
  box-sizing: border-box;
  transition: border-color 120ms ease;
}
.profile-input::placeholder {
  color: var(--text-placeholder);
}
.profile-input:focus {
  border-color: var(--color-primary);
}
.profile-input.invalid {
  border-color: var(--color-danger);
}
.field-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 16px;
  color: var(--text-secondary);
}
.field-hint.error {
  color: var(--color-danger);
}
.profile-footer {
  margin-top: 24px;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.btn-secondary,
.btn-primary {
  height: 40px;
  padding: 0 20px;
  border-radius: var(--radius-input);
  font-size: 15px;
  cursor: pointer;
  transition: background-color 120ms ease;
}
.btn-secondary {
  border: 1px solid #e3e3e4;
  background: #fff;
  color: var(--text-primary);
}
.btn-secondary:hover:not(:disabled) {
  background: var(--color-hover);
}
.btn-primary {
  border: 0;
  background: var(--color-primary);
  color: #fff;
}
.btn-primary:hover:not(:disabled) {
  background: var(--color-primary-hover);
}
.btn-primary:disabled {
  background: var(--color-disabled-bg);
  color: var(--text-placeholder);
  cursor: not-allowed;
}
.icon-close:disabled,
.upload-btn:disabled,
.reset-link:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
