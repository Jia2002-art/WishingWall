<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'

import { MAX_CONTENT_CHARS, countChars } from '../lib/content'
import { sanitizeHtml } from '../lib/sanitize'
import { useToastStore } from '../stores/toast'
import AppIcon from './AppIcon.vue'

type FormatCommand =
  | 'bold'
  | 'italic'
  | 'underline'
  | 'strikeThrough'
  | 'insertUnorderedList'
  | 'insertOrderedList'

const TOOLS: { command: FormatCommand; icon: string; label: string }[] = [
  { command: 'bold', icon: 'bold', label: '加粗' },
  { command: 'italic', icon: 'italic', label: '斜体' },
  { command: 'underline', icon: 'underline', label: '下划线' },
  { command: 'strikeThrough', icon: 'strike', label: '删除线' },
  { command: 'insertUnorderedList', icon: 'list-ul', label: '无序列表' },
  { command: 'insertOrderedList', icon: 'list-ol', label: '有序列表' },
]

const props = withDefaults(
  defineProps<{
    mode: 'create' | 'edit'
    initialHtml?: string
    submitting?: boolean
  }>(),
  { initialHtml: '', submitting: false },
)

const emit = defineEmits<{
  close: []
  submit: [html: string]
}>()

const toast = useToastStore()
const editorRef = ref<HTMLDivElement | null>(null)
const count = ref(0)
const active = reactive<Record<FormatCommand, boolean>>({
  bold: false,
  italic: false,
  underline: false,
  strikeThrough: false,
  insertUnorderedList: false,
  insertOrderedList: false,
})

let lastLimitWarn = 0
let selectionTimer: number | null = null

const isEmpty = computed(() => count.value === 0)
const isLimit = computed(() => count.value >= MAX_CONTENT_CHARS)
const submitDisabled = computed(
  () => isEmpty.value || props.submitting || count.value > MAX_CONTENT_CHARS,
)
const submitLabel = computed(() => {
  if (props.submitting) return props.mode === 'create' ? '发表中…' : '保存中…'
  return props.mode === 'create' ? '马上发表' : '保存修改'
})
const dialogLabel = computed(() => (props.mode === 'edit' ? '编辑想法' : '发表新想法'))
let lastFocused: HTMLElement | null = null

function updateCount(): void {
  count.value = countChars(editorRef.value?.textContent ?? '')
}

function warnLimit(message = `最多输入 ${MAX_CONTENT_CHARS} 字`): void {
  const now = Date.now()
  if (now - lastLimitWarn < 1200) return
  lastLimitWarn = now
  toast.push('error', message)
}

function selectionChars(): number {
  const el = editorRef.value
  const sel = window.getSelection()
  if (!el || !sel || sel.rangeCount === 0 || !sel.anchorNode) return 0
  if (!el.contains(sel.anchorNode)) return 0
  return countChars(sel.toString())
}

function onInput(): void {
  updateCount()
  updateActive()
}

function onBeforeInput(event: Event): void {
  const ev = event as InputEvent
  const type = ev.inputType ?? ''
  if (!type.startsWith('insert')) return
  if (type === 'insertFromPaste' || type === 'insertFromDrop') return
  let incoming = 0
  if (
    type === 'insertText' ||
    type === 'insertCompositionText' ||
    type === 'insertReplacementText'
  ) {
    incoming = countChars(ev.data ?? '')
  }
  const selected = selectionChars()
  if (count.value - selected + incoming > MAX_CONTENT_CHARS) {
    ev.preventDefault()
    warnLimit()
  }
}

function insertPlainText(raw: string): void {
  const el = editorRef.value
  if (!el) return
  const text = raw.replace(/\r\n?/g, '\n')
  if (!text) return
  el.focus()
  const selected = selectionChars()
  const remaining = MAX_CONTENT_CHARS - (count.value - selected)
  if (remaining <= 0) {
    warnLimit()
    return
  }
  let clipped = ''
  let used = 0
  for (const ch of text) {
    const cost = /\s/.test(ch) ? 0 : 1
    if (used + cost > remaining) break
    clipped += ch
    used += cost
  }
  if (clipped.length < text.length) {
    toast.push('info', `内容已截断至 ${MAX_CONTENT_CHARS} 字以内`)
  }
  if (!clipped) return
  try {
    document.execCommand('insertText', false, clipped)
  } catch {
    /* ignore: execCommand unavailable */
  }
  void nextTick(() => {
    updateCount()
    updateActive()
  })
}

function onPaste(event: ClipboardEvent): void {
  event.preventDefault()
  const text = event.clipboardData?.getData('text/plain') ?? ''
  insertPlainText(text)
}

function onDrop(event: DragEvent): void {
  event.preventDefault()
  const text = event.dataTransfer?.getData('text/plain') ?? ''
  if (text) insertPlainText(text)
}

function updateActive(): void {
  const el = editorRef.value
  const sel = window.getSelection()
  if (!el || !sel || sel.rangeCount === 0 || !sel.anchorNode || !el.contains(sel.anchorNode)) {
    return
  }
  for (const tool of TOOLS) {
    let state = false
    try {
      state = document.queryCommandState(tool.command)
    } catch {
      state = false
    }
    active[tool.command] = state
  }
}

function onSelectionChange(): void {
  if (selectionTimer !== null) return
  selectionTimer = window.setTimeout(() => {
    selectionTimer = null
    updateActive()
  }, 40)
}

function applyFormat(command: FormatCommand): void {
  const el = editorRef.value
  if (!el) return
  if (props.submitting) return
  el.focus()
  try {
    document.execCommand(command, false)
  } catch {
    /* ignore: execCommand unavailable */
  }
  updateCount()
  updateActive()
}

function onSubmit(): void {
  if (submitDisabled.value) return
  emit('submit', editorRef.value?.innerHTML ?? '')
}

function onWindowKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || event.isComposing) return
  event.stopPropagation()
  if (!props.submitting) emit('close')
}

onMounted(async () => {
  if (typeof document !== 'undefined') {
    lastFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
  }
  document.addEventListener('selectionchange', onSelectionChange)
  window.addEventListener('keydown', onWindowKeydown)
  await nextTick()
  const el = editorRef.value
  if (!el) return
  try {
    document.execCommand('styleWithCSS', false, 'false')
  } catch {
    /* ignore */
  }
  el.innerHTML = props.initialHtml ? sanitizeHtml(props.initialHtml) : ''
  updateCount()
  el.focus()
  try {
    const range = document.createRange()
    range.selectNodeContents(el)
    range.collapse(false)
    const sel = window.getSelection()
    sel?.removeAllRanges()
    sel?.addRange(range)
  } catch {
    /* ignore: jsdom / restricted environments */
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('selectionchange', onSelectionChange)
  window.removeEventListener('keydown', onWindowKeydown)
  if (selectionTimer !== null) {
    clearTimeout(selectionTimer)
    selectionTimer = null
  }
  // Return keyboard focus to whatever opened the dialog.
  if (lastFocused && lastFocused.isConnected) lastFocused.focus()
})
</script>

<template>
  <div
    class="compose-card"
    role="dialog"
    aria-modal="true"
    :aria-label="dialogLabel"
    @pointerdown.stop
  >
    <h2 class="compose-title">{{ dialogLabel }}</h2>
    <button
      type="button"
      class="compose-close"
      aria-label="关闭"
      :disabled="submitting"
      @click="emit('close')"
    >
      <AppIcon name="close" :size="14" />
    </button>

    <div class="compose-body">
      <div class="rich-box" :class="{ invalid: count > MAX_CONTENT_CHARS }">
        <div class="rich-toolbar" role="toolbar" aria-label="文本格式">
          <button
            v-for="tool in TOOLS"
            :key="tool.command"
            type="button"
            class="tool-btn"
            :class="{ active: active[tool.command] }"
            :title="tool.label"
            :aria-label="tool.label"
            :aria-pressed="active[tool.command]"
            @mousedown.prevent
            @click="applyFormat(tool.command)"
          >
            <AppIcon :name="tool.icon" :size="16" />
          </button>
        </div>

        <div
          ref="editorRef"
          class="rich-editor"
          contenteditable="true"
          role="textbox"
          aria-multiline="true"
          aria-label="想法内容"
          spellcheck="false"
          @input="onInput"
          @beforeinput="onBeforeInput"
          @paste.prevent="onPaste"
          @drop.prevent="onDrop"
          @keydown.enter.stop
        />
        <div v-if="isEmpty" class="rich-placeholder" aria-hidden="true">写下你的想法…</div>
        <span class="char-counter" :class="{ limit: isLimit }">{{ count }}/{{ MAX_CONTENT_CHARS }}</span>
      </div>
    </div>

    <button type="button" class="compose-submit" :disabled="submitDisabled" @click="onSubmit">
      {{ submitLabel }}
    </button>
  </div>
</template>

<style scoped>
.compose-card {
  position: relative;
  width: 600px;
  height: 452px;
  border-radius: var(--radius-compose);
  border: 1px solid var(--color-line);
  background: #fff;
  box-shadow: var(--shadow-float);
  box-sizing: border-box;
}
.compose-title {
  position: absolute;
  left: 24px;
  top: 24px;
  margin: 0;
  font-size: 16px;
  line-height: 16px;
  font-weight: 400;
  color: var(--text-primary);
}
.compose-close {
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
.compose-close:hover {
  background: var(--color-hover);
}
.compose-body {
  position: absolute;
  left: 24px;
  top: 60px;
  width: 552px;
}
.rich-box {
  position: relative;
  width: 552px;
  height: 300px;
  padding: 8px;
  border: 1px solid #e3e3e4;
  border-radius: 12px;
  background: #fff;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  transition: border-color 120ms ease;
}
.rich-box:focus-within {
  border-color: var(--color-primary);
}
.rich-box.invalid {
  border-color: var(--color-danger);
}
.rich-toolbar {
  display: flex;
  gap: 9px;
  height: 30px;
  flex: none;
}
.tool-btn {
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 9px;
  background: #fff;
  color: var(--text-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}
.tool-btn:hover {
  background: var(--color-hover);
}
.tool-btn.active {
  background: var(--color-primary-soft);
  color: var(--color-primary);
}
.rich-editor {
  flex: 1;
  min-height: 0;
  margin-top: 6px;
  padding: 6px 8px 22px;
  font-size: 16px;
  line-height: 24px;
  color: var(--text-primary);
  outline: none;
  overflow-y: auto;
  word-break: break-word;
  overflow-wrap: anywhere;
}
.rich-editor :deep(b) {
  font-weight: 700;
}
.rich-editor :deep(i) {
  font-style: italic;
}
.rich-editor :deep(u) {
  text-decoration: underline;
}
.rich-editor :deep(s) {
  text-decoration: line-through;
}
.rich-editor :deep(ul) {
  margin: 0;
  padding-left: 22px;
  list-style: disc;
}
.rich-editor :deep(ol) {
  margin: 0;
  padding-left: 22px;
  list-style: decimal;
}
.rich-editor :deep(li) {
  margin: 0;
  padding: 0;
}
.rich-placeholder {
  position: absolute;
  left: 17px;
  top: 51px;
  font-size: 16px;
  line-height: 24px;
  color: var(--text-placeholder);
  pointer-events: none;
}
.char-counter {
  position: absolute;
  right: 16px;
  bottom: 10px;
  font-size: 12px;
  line-height: 16px;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.char-counter.limit {
  color: var(--color-danger);
}
.compose-submit {
  position: absolute;
  left: 50%;
  top: 380px;
  transform: translateX(-50%);
  width: 200px;
  height: 48px;
  border: 0;
  border-radius: 12px;
  background: var(--color-black);
  color: #fff;
  font-size: 16px;
  cursor: pointer;
  transition: background-color 120ms ease;
}
.compose-submit:hover:not(:disabled) {
  background: var(--color-black-hover);
}
.compose-submit:disabled {
  background: var(--color-disabled-bg);
  color: var(--text-placeholder);
  cursor: not-allowed;
}
</style>
