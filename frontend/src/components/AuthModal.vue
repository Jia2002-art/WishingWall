<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

import { errorMessage } from '../api/http'
import { useAuthStore } from '../stores/auth'
import { useToastStore } from '../stores/toast'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ mode: 'login' | 'register' }>()

const emit = defineEmits<{
  close: []
}>()

const auth = useAuthStore()
const toast = useToastStore()

const mode = ref<'login' | 'register'>(props.mode)
const username = ref('')
const password = ref('')
const nickname = ref('')
const remember = ref(false)
const showPassword = ref(false)
const submitting = ref(false)
const fieldError = ref(false)
const usernameInput = ref<HTMLInputElement | null>(null)
let lastFocused: HTMLElement | null = null

const isLogin = computed(() => mode.value === 'login')
const heading = computed(() =>
  isLogin.value ? '账号登录解锁更多功能' : '注册为 WishingWall 用户',
)
const canSubmit = computed(
  () => username.value.trim().length > 0 && password.value.length > 0 && !submitting.value,
)
const agreementPrefix = computed(() => (isLogin.value ? '登录' : '注册'))

function switchMode(next: 'login' | 'register'): void {
  mode.value = next
  fieldError.value = false
}

function onFieldInput(): void {
  fieldError.value = false
}

async function onSubmit(): Promise<void> {
  if (!canSubmit.value) return
  const name = username.value.trim()
  if (!isLogin.value) {
    if (!/^[A-Za-z0-9_\u4e00-\u9fff]{3,20}$/.test(name)) {
      fieldError.value = true
      toast.push('error', '账号需为 3–20 位字母、数字、下划线或中文')
      return
    }
    if (password.value.length < 6 || password.value.length > 30) {
      fieldError.value = true
      toast.push('error', '密码长度需为 6–30 位')
      return
    }
  }

  submitting.value = true
  fieldError.value = false
  try {
    if (isLogin.value) {
      await auth.login(name, password.value, remember.value)
      toast.push('success', '登录成功！')
    } else {
      await auth.register(name, password.value, nickname.value.trim() || undefined)
      toast.push('success', '注册成功！')
    }
    emit('close')
  } catch (err) {
    fieldError.value = true
    toast.push('error', errorMessage(err))
  } finally {
    submitting.value = false
  }
}

function onEscape(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || event.isComposing) return
  event.stopPropagation()
  if (!submitting.value) emit('close')
}

onMounted(() => {
  if (typeof document !== 'undefined') {
    lastFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
  }
  window.addEventListener('keydown', onEscape)
  void nextTick(() => usernameInput.value?.focus())
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEscape)
  // Return keyboard focus to whatever opened the dialog.
  if (lastFocused && lastFocused.isConnected) lastFocused.focus()
})
</script>

<template>
  <div class="auth-card" role="dialog" aria-modal="true" :aria-label="heading" @pointerdown.stop>
    <button
      type="button"
      class="icon-close"
      aria-label="关闭"
      :disabled="submitting"
      @click="emit('close')"
    >
      <AppIcon name="close" :size="14" />
    </button>

    <h2 class="auth-heading">{{ heading }}</h2>

    <form class="auth-form" :class="{ register: !isLogin }" novalidate @submit.prevent="onSubmit">
      <input
        ref="usernameInput"
        v-model="username"
        class="auth-input"
        :class="{ invalid: fieldError }"
        type="text"
        name="username"
        placeholder="输入用户账号"
        autocomplete="username"
        maxlength="20"
        spellcheck="false"
        autocapitalize="off"
        @input="onFieldInput"
      />

      <input
        v-if="!isLogin"
        v-model="nickname"
        class="auth-input nickname"
        type="text"
        name="nickname"
        placeholder="昵称（选填，默认同账号）"
        autocomplete="nickname"
        maxlength="20"
        spellcheck="false"
        @input="onFieldInput"
      />

      <div class="password-wrap">
        <input
          v-model="password"
          class="auth-input password"
          :class="{ invalid: fieldError }"
          :type="showPassword ? 'text' : 'password'"
          name="password"
          placeholder="输入6-30位密码"
          :autocomplete="isLogin ? 'current-password' : 'new-password'"
          maxlength="30"
          @input="onFieldInput"
        />
        <button
          type="button"
          class="eye-btn"
          :aria-label="showPassword ? '隐藏密码' : '显示密码'"
          :title="showPassword ? '隐藏密码' : '显示密码'"
          @click="showPassword = !showPassword"
        >
          <AppIcon :name="showPassword ? 'eye' : 'eye-off'" :size="18" />
        </button>
      </div>

      <button type="submit" class="auth-btn" :disabled="!canSubmit">
        {{
          submitting
            ? isLogin
              ? '登录中…'
              : '注册中…'
            : isLogin
              ? '登录'
              : '注册'
        }}
      </button>

      <div v-if="isLogin" class="options-row">
        <button
          type="button"
          class="checkbox-label"
          role="checkbox"
          :aria-checked="remember"
          @click="remember = !remember"
        >
          <span class="custom-checkbox" :class="{ checked: remember }">
            <AppIcon v-if="remember" name="check" :size="11" />
          </span>
          <span>自动登录</span>
        </button>
        <button type="button" class="switch-link" @click="switchMode('register')">
          没有账号？去注册
        </button>
      </div>

      <div v-else class="switch-row">
        <button type="button" class="switch-link" @click="switchMode('login')">
          已有账号？去登录
        </button>
      </div>

      <p class="auth-agreement">
        <AppIcon name="shield" :size="16" class="agreement-icon" />
        <span>{{ agreementPrefix }}视为您已阅读并同意 用户协议、隐私政策</span>
      </p>
    </form>
  </div>
</template>

<style scoped>
.auth-card {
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
.auth-heading {
  margin: 16px 0 0;
  font-size: 20px;
  line-height: 20px;
  font-weight: 500;
  color: var(--text-title);
}
.auth-form {
  margin-top: 24px;
  display: flex;
  flex-direction: column;
}
.auth-input {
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
.auth-input::placeholder {
  color: var(--text-placeholder);
}
.auth-input:focus {
  border-color: var(--color-primary);
}
.auth-input.invalid {
  border-color: var(--color-danger);
}
.auth-input.password {
  padding-right: 48px;
}
.auth-input.nickname {
  margin-top: 12px;
}
.password-wrap {
  position: relative;
  margin-top: 12px;
}
.eye-btn {
  position: absolute;
  right: 15px;
  top: 15px;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.eye-btn:hover {
  color: var(--text-body-2);
}
.auth-btn {
  margin-top: 12px;
  width: 100%;
  height: 48px;
  border: 0;
  border-radius: var(--radius-input);
  background: var(--color-primary);
  color: #fff;
  font-size: 16px;
  cursor: pointer;
  transition: background-color 120ms ease;
}
.auth-btn:hover:not(:disabled) {
  background: var(--color-primary-hover);
}
.auth-btn:disabled {
  background: var(--color-disabled-bg);
  color: var(--text-placeholder);
  cursor: not-allowed;
}
.options-row {
  margin-top: 12px;
  height: 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.checkbox-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 0;
  border: 0;
  background: transparent;
  color: #50525c;
  font-size: 14px;
  line-height: 16px;
  cursor: pointer;
}
.custom-checkbox {
  width: 16px;
  height: 16px;
  border-radius: 6px;
  border: 1px solid var(--color-line);
  background: #fff;
  box-sizing: border-box;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
}
.custom-checkbox.checked {
  background: var(--color-primary);
  border-color: var(--color-primary);
}
.switch-row {
  margin-top: 12px;
  display: flex;
  justify-content: center;
  line-height: 20px;
}
.switch-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary);
  font-size: 14px;
  line-height: 16px;
  cursor: pointer;
}
.switch-row .switch-link {
  line-height: 20px;
}
.switch-link:hover {
  text-decoration: underline;
}
.auth-agreement {
  margin: 40px 0 0;
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 14px;
  line-height: 16px;
  color: var(--text-secondary);
}
.auth-form.register .auth-agreement {
  margin-top: 8px;
}
.agreement-icon {
  color: #c9cad0;
  margin-left: 2px;
}
</style>
