<script setup lang="ts">
import { ref } from 'vue'
import {
  apiFetch,
  DEFAULT_NATIVE_SERVER,
  getServerBase,
  isNativeShell,
  setServerBase,
  setToken,
  type UserInfo,
} from '../api'
import MobileAppDialog from './MobileAppDialog.vue'

const props = defineProps<{ appName: string }>()
const emit = defineEmits<{ (e: 'logged-in', user: UserInfo): void }>()

const username = ref('')
const password = ref('')
const showPw = ref(false)
const loading = ref(false)
const errorMsg = ref('')
const userInputRef = ref<HTMLInputElement | null>(null)

const isNative = isNativeShell()
const serverUrl = ref(getServerBase() || (isNative ? DEFAULT_NATIVE_SERVER : ''))
const pingStatus = ref('')
const pinging = ref(false)
const mobileDialogRef = ref<InstanceType<typeof MobileAppDialog> | null>(null)

function clearError() {
  if (errorMsg.value) errorMsg.value = ''
}

function saveServerUrl() {
  setServerBase(serverUrl.value)
}

async function testConnection() {
  saveServerUrl()
  pinging.value = true
  pingStatus.value = ''
  try {
    const r = await apiFetch<{ ok: boolean; app_name?: string }>('/api/health')
    pingStatus.value = r.ok ? `✅ 连接成功（${r.app_name || '服务在线'}）` : '⚠️ 返回异常'
  } catch (e) {
    pingStatus.value = `❌ 无法连接：${e instanceof Error ? e.message : '请确认已连实验室 Wi-Fi/VPN 且服务已启动'}`
  } finally {
    pinging.value = false
  }
}

async function onSubmit() {
  if (loading.value) return
  saveServerUrl()
  errorMsg.value = ''
  loading.value = true
  try {
    const res = await apiFetch<{ token: string; user: UserInfo }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: username.value.trim(), password: password.value }),
    })
    setToken(res.token)
    emit('logged-in', res.user)
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '登录失败，请检查服务器地址、网络或账号密码'
    userInputRef.value?.focus()
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="login-shell">
    <section class="login-card" aria-labelledby="login-heading">
      <div class="brand-row">
        <div class="brand-logo" aria-hidden="true">🏛️</div>
        <div>
          <h1 id="login-heading">{{ props.appName }}</h1>
          <p class="subtitle">多模型 · 多模态政务与法律法规智能体平台</p>
        </div>
      </div>

      <form method="post" action="/api/auth/login" @submit.prevent="onSubmit">
        <div class="field-group">
          <label for="login-username">账号 <span aria-hidden="true">*</span></label>
          <input
            id="login-username"
            ref="userInputRef"
            v-model="username"
            name="username"
            type="text"
            autocomplete="username"
            autocorrect="off"
            autocapitalize="none"
            spellcheck="false"
            enterkeyhint="next"
            required
            :aria-invalid="errorMsg ? 'true' : undefined"
            :aria-describedby="errorMsg ? 'login-error' : undefined"
            @input="clearError"
          />
        </div>

        <div class="field-group">
          <div class="pw-label-row">
            <label for="login-password">密码 <span aria-hidden="true">*</span></label>
            <button
              type="button"
              class="pw-toggle"
              :aria-pressed="showPw ? 'true' : 'false'"
              aria-describedby="pw-toggle-warn"
              @click="showPw = !showPw"
            >
              {{ showPw ? '隐藏密码' : '显示密码' }}
            </button>
            <span id="pw-toggle-warn" class="visually-hidden">开启后密码将以明文显示在屏幕上</span>
          </div>
          <input
            id="login-password"
            v-model="password"
            name="password"
            :type="showPw ? 'text' : 'password'"
            autocomplete="current-password"
            enterkeyhint="done"
            required
            :aria-invalid="errorMsg ? 'true' : undefined"
            :aria-describedby="errorMsg ? 'login-error' : undefined"
            @input="clearError"
          />
        </div>

        <!-- 移动端原生 App 默认展开服务器地址配置，网页端折叠可按需调整 -->
        <details class="srv-details" :open="isNative || Boolean(serverUrl)">
          <summary>🌐 服务器地址配置（App / 跨端连接）</summary>
          <div class="srv-box">
            <label for="login-server-url" class="visually-hidden">后端服务器地址</label>
            <input
              id="login-server-url"
              v-model="serverUrl"
              type="url"
              placeholder="例如 http://192.168.69.236:8090（同源网页可留空）"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
              @change="saveServerUrl"
            />
            <div class="srv-actions">
              <button type="button" class="btn" :disabled="pinging" @click="testConnection">
                {{ pinging ? '检测中…' : '🔌 测试服务器连通' }}
              </button>
              <span v-if="pingStatus" class="ping-msg">{{ pingStatus }}</span>
            </div>
          </div>
        </details>

        <div id="login-error" role="status" aria-live="polite" class="error-box" :hidden="!errorMsg">
          {{ errorMsg }}
        </div>

        <button type="submit" class="btn btn-primary submit-btn" :disabled="loading">
          {{ loading ? '正在登录…' : '登录系统' }}
        </button>
      </form>

      <div v-if="!isNative" class="mobile-entry-row">
        <button type="button" class="btn btn-ghost mobile-entry-btn" @click="mobileDialogRef?.show()">
          📱 下载安装 iOS / Android 手机客户端
        </button>
      </div>

      <footer class="login-foot">
        实验室内网 / VPN 访问 · 研究原型回答不构成正式法律意见
      </footer>
    </section>

    <MobileAppDialog ref="mobileDialogRef" />
  </main>
</template>

<style scoped>
.login-shell {
  min-height: 100%;
  min-height: 100dvh;
  display: grid;
  place-items: center;
  padding: max(1.2rem, env(safe-area-inset-top, 0px)) 1.2rem max(1.2rem, env(safe-area-inset-bottom, 0px));
  background: var(--bg-sidebar);
}
.login-card {
  width: 100%;
  max-width: 430px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: clamp(1.35rem, 4vw, 2rem);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.08);
}
.brand-row {
  display: flex;
  align-items: center;
  gap: 0.9rem;
  margin-bottom: 1.5rem;
}
.brand-logo {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: var(--brand-soft);
  display: grid;
  place-items: center;
  font-size: 1.5rem;
  flex-shrink: 0;
}
h1 {
  margin: 0;
  font-size: 1.28rem;
}
.subtitle {
  margin: 0.2rem 0 0;
  font-size: 0.82rem;
  color: var(--text-muted);
}
.field-group {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  margin-block-end: 1.05rem;
}
.field-group label {
  font-size: 0.88rem;
  font-weight: 600;
}
.pw-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.pw-toggle {
  border: 0;
  background: transparent;
  color: var(--brand);
  font-size: 0.8rem;
  cursor: pointer;
  padding: 0.15rem 0.35rem;
  border-radius: 6px;
}
.pw-toggle:hover {
  background: var(--bg-hover);
}
.field-group input,
.srv-box input {
  width: 100%;
  min-height: 46px;
  padding: 0.6rem 0.85rem;
  border-radius: 10px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
}
.srv-details {
  margin-bottom: 1.05rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
  padding: 0.45rem 0.75rem;
  font-size: 0.82rem;
}
.srv-details summary {
  cursor: pointer;
  font-weight: 500;
  color: var(--text-sub);
}
.srv-box {
  margin-top: 0.55rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.srv-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.ping-msg {
  font-size: 0.78rem;
}
.error-box {
  margin-bottom: 1rem;
  padding: 0.6rem 0.8rem;
  border-radius: 10px;
  background: var(--err-bg);
  color: var(--err);
  font-size: 0.85rem;
}
.submit-btn {
  width: 100%;
  min-height: 46px;
  font-size: 0.95rem;
}
.mobile-entry-row {
  margin-top: 0.75rem;
  text-align: center;
}
.mobile-entry-btn {
  width: 100%;
  color: var(--brand);
  font-size: 0.84rem;
}
.login-foot {
  margin-top: 1.1rem;
  text-align: center;
  font-size: 0.75rem;
  color: var(--text-muted);
}
</style>
