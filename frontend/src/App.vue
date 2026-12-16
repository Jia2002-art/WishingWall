<script setup lang="ts">
import { onMounted, ref } from 'vue'

interface HealthDep {
  ok: boolean
  latencyMs?: number
  version?: string
  error?: string
}

interface HealthPayload {
  status: 'ok' | 'degraded'
  service: string
  instance: string
  time: string
  deps: {
    mysql?: HealthDep
    redis?: HealthDep
  }
}

const health = ref<HealthPayload | null>(null)
const errorMessage = ref('')

async function loadHealth() {
  errorMessage.value = ''
  try {
    const resp = await fetch('/api/health', { cache: 'no-store' })
    health.value = (await resp.json()) as HealthPayload
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : '请求失败'
  }
}

onMounted(loadHealth)
</script>

<template>
  <main class="boot">
    <h1>实时评论墙</h1>
    <p class="subtitle">M1 基础设施骨架 · 前端界面将在 M2 实现</p>
    <section v-if="health" class="card">
      <p>
        服务状态：<strong :class="health.status === 'ok' ? 'ok' : 'bad'">
          {{ health.status === 'ok' ? '正常' : '异常' }}
        </strong>
      </p>
      <p>接口实例：{{ health.instance }}</p>
      <p>
        MySQL：{{ health.deps.mysql?.ok ? `正常（${health.deps.mysql.latencyMs} ms）` : '异常' }}
      </p>
      <p>
        Redis：{{ health.deps.redis?.ok ? `正常（v${health.deps.redis.version}）` : '异常' }}
      </p>
      <button type="button" @click="loadHealth">重新检测</button>
    </section>
    <p v-else-if="errorMessage" class="bad">无法连接后端：{{ errorMessage }}</p>
    <p v-else>正在检测服务状态…</p>
  </main>
</template>

<style scoped>
.boot {
  min-height: 100vh;
  margin: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  background: #fafafc;
  color: #000311;
  font-family: 'PingFang SC', 'Microsoft YaHei', 'Noto Sans SC', system-ui, sans-serif;
}
h1 {
  margin: 0;
  font-size: 28px;
}
.subtitle {
  margin: 0 0 12px;
  color: #848691;
  font-size: 14px;
}
.card {
  min-width: 320px;
  padding: 20px 24px;
  background: #fff;
  border-radius: 20px;
  box-shadow: 2px 2px 10px rgba(0, 0, 0, 0.1);
}
.card p {
  margin: 6px 0;
  font-size: 14px;
}
.ok {
  color: #32c95a;
}
.bad {
  color: #ff264a;
}
button {
  margin-top: 8px;
  padding: 8px 16px;
  border: 0;
  border-radius: 8px;
  background: #1677ff;
  color: #fff;
  cursor: pointer;
}
</style>
