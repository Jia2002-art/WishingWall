<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import { useAuthStore } from '../stores/auth'
import type { User } from '../types'
import AppIcon from './AppIcon.vue'
import UserAvatar from './UserAvatar.vue'

const props = defineProps<{ onlineUsers: User[] }>()

const emit = defineEmits<{
  login: []
  logout: []
  editProfile: []
}>()

// Presence comes from the WS snapshot / presence.updated events (M3).
const MAX_VISIBLE = 8
const visibleUsers = computed(() => props.onlineUsers.slice(0, MAX_VISIBLE))
const extraCount = computed(() => Math.max(0, props.onlineUsers.length - MAX_VISIBLE))
const allNames = computed(() => props.onlineUsers.map((u) => u.nickname).join('、'))

const auth = useAuthStore()

const showPeople = ref(false)
const showAccount = ref(false)
const peoplePopRef = ref<HTMLElement | null>(null)
const accountPopRef = ref<HTMLElement | null>(null)
const moreBtnRef = ref<HTMLElement | null>(null)
const footerBtnRef = ref<HTMLElement | null>(null)

function togglePeople(): void {
  showPeople.value = !showPeople.value
  showAccount.value = false
}

function toggleAccount(): void {
  if (!auth.user) {
    emit('login')
    return
  }
  showAccount.value = !showAccount.value
  showPeople.value = false
}

function onEditProfile(): void {
  showAccount.value = false
  emit('editProfile')
}

function onLogout(): void {
  showAccount.value = false
  emit('logout')
}

function onDocumentPointerDown(event: PointerEvent): void {
  const target = event.target as Node | null
  if (!target) return
  if (showPeople.value) {
    const inside =
      peoplePopRef.value?.contains(target) || moreBtnRef.value?.contains(target)
    if (!inside) showPeople.value = false
  }
  if (showAccount.value) {
    const inside =
      accountPopRef.value?.contains(target) || footerBtnRef.value?.contains(target)
    if (!inside) showAccount.value = false
  }
}

onMounted(() => document.addEventListener('pointerdown', onDocumentPointerDown, true))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onDocumentPointerDown, true))
</script>

<template>
  <aside class="sidebar">
    <div class="sidebar-logo" aria-hidden="true">
      <AppIcon name="logo" :size="30" />
    </div>
    <div class="sidebar-divider" />

    <div class="online-list" aria-label="在线成员">
      <div
        v-for="user in visibleUsers"
        :key="user.id"
        class="online-item"
        :title="user.nickname"
      >
        <UserAvatar :user="user" :size="36" />
        <span class="online-dot" />
      </div>
      <button
        v-if="extraCount > 0"
        ref="moreBtnRef"
        type="button"
        class="online-more"
        :title="allNames"
        :aria-label="`查看全部 ${onlineUsers.length} 位在线成员`"
        @click.stop="togglePeople"
      >
        +{{ extraCount }}
      </button>
    </div>

    <div v-if="showPeople" ref="peoplePopRef" class="sidebar-popover people-popover">
      <div class="popover-title">在线成员 · {{ onlineUsers.length }}</div>
      <div v-for="user in onlineUsers" :key="user.id" class="people-row">
        <span class="people-avatar">
          <UserAvatar :user="user" :size="28" />
          <span class="online-dot small" />
        </span>
        <span class="people-name">{{ user.nickname }}</span>
      </div>
    </div>

    <div class="sidebar-footer">
      <button
        v-if="auth.user"
        ref="footerBtnRef"
        type="button"
        class="footer-avatar"
        :title="auth.user.nickname"
        :aria-label="`当前用户 ${auth.user.nickname}，点击打开账户菜单`"
        @click.stop="toggleAccount"
      >
        <UserAvatar :user="auth.user" :size="36" />
        <span class="online-dot" />
      </button>
      <button
        v-else
        type="button"
        class="footer-avatar"
        aria-label="登录"
        title="登录"
        @click.stop="emit('login')"
      >
        <span class="anon-circle"><AppIcon name="person" :size="18" /></span>
      </button>

      <div v-if="showAccount && auth.user" ref="accountPopRef" class="sidebar-popover account-popover">
        <div class="account-name">{{ auth.user.nickname }}</div>
        <div class="account-username">@{{ auth.user.username }}</div>
        <button type="button" class="edit-profile-btn" @click.stop="onEditProfile">编辑资料</button>
        <button type="button" class="logout-btn" @click.stop="onLogout">退出登录</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  position: absolute;
  left: 0;
  top: 0;
  width: 72px;
  height: 1010px;
  background: var(--color-sidebar);
  border-right: 1px solid var(--color-line);
  z-index: 30;
}
.sidebar-logo {
  position: absolute;
  left: 21px;
  top: 18px;
  width: 30px;
  height: 30px;
  color: var(--text-primary);
}
.sidebar-divider {
  position: absolute;
  left: 21px;
  top: 72px;
  width: 30px;
  height: 1px;
  background: var(--color-line);
}
.online-list {
  position: absolute;
  left: 0;
  top: 97px;
  width: 72px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 18px;
}
.online-item {
  position: relative;
  width: 36px;
  height: 36px;
}
.online-dot {
  position: absolute;
  right: 1px;
  bottom: -2px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--color-online);
  border: 1.5px solid #fff;
  box-sizing: border-box;
  pointer-events: none;
}
.online-more {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 0;
  background: var(--color-hover);
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.online-more:hover {
  background: var(--color-line);
}
.sidebar-popover {
  position: absolute;
  left: 78px;
  background: #fff;
  border: 1px solid var(--color-line);
  border-radius: 12px;
  box-shadow: 2px 2px 10px rgba(0, 0, 0, 0.12);
  z-index: 40;
}
.people-popover {
  top: 97px;
  width: 196px;
  padding: 8px;
  max-height: 420px;
  overflow-y: auto;
}
.popover-title {
  font-size: 12px;
  color: var(--text-secondary);
  padding: 4px 8px 8px;
}
.people-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 8px;
}
.people-row:hover {
  background: var(--color-hover);
}
.people-avatar {
  position: relative;
  width: 28px;
  height: 28px;
  flex: none;
}
.online-dot.small {
  width: 8px;
  height: 8px;
  right: 0;
  bottom: -1px;
}
.people-name {
  font-size: 13px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sidebar-footer {
  position: absolute;
  left: 18px;
  bottom: 18px;
  width: 36px;
  height: 36px;
}
.footer-avatar {
  position: relative;
  width: 36px;
  height: 36px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  display: block;
}
.anon-circle {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: #e3e3e4;
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
}
.anon-circle:hover,
.footer-avatar:hover .anon-circle {
  background: #d6d6d9;
}
.account-popover {
  bottom: 0;
  left: 62px;
  width: 176px;
  padding: 12px 12px 10px;
  cursor: default;
}
.account-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  line-height: 20px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.account-username {
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 16px;
  margin-top: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.edit-profile-btn,
.logout-btn {
  width: 100%;
  height: 32px;
  border: 0;
  border-radius: 8px;
  background: var(--color-hover);
  font-size: 13px;
  cursor: pointer;
}
.edit-profile-btn {
  margin-top: 10px;
  color: var(--color-primary);
}
.edit-profile-btn:hover {
  background: var(--color-primary-soft);
}
.logout-btn {
  margin-top: 8px;
  color: var(--color-danger);
}
.logout-btn:hover {
  background: #ffeef0;
}
</style>
