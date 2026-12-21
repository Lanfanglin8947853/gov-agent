<script setup lang="ts">
import { ref } from 'vue'
import { DEFAULT_NATIVE_SERVER, getServerBase, isNativeShell, setServerBase } from '../api'
import { openModal } from '../utils/dialog'
import { schemePref, setThemePref, systemIsDark, type ColorSchemePref } from '../utils/theme'

const props = defineProps<{ topK: number }>()
const emit = defineEmits<{ (e: 'update:topK', v: number): void }>()

const dialogRef = ref<HTMLDialogElement | null>(null)
const serverUrl = ref(getServerBase())

function show() {
  serverUrl.value = getServerBase()
  openModal(dialogRef.value)
}

function applyServerUrl() {
  setServerBase(serverUrl.value)
}

function resetServerUrl() {
  serverUrl.value = isNativeShell() ? DEFAULT_NATIVE_SERVER : ''
  setServerBase(serverUrl.value)
}

function onSchemeChange(val: ColorSchemePref) {
  setThemePref(val)
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="settings-title" class="settings-dialog">
    <header class="dialog-head">
      <h1 id="settings-title">偏好设置</h1>
      <form method="dialog">
        <button type="submit" class="btn btn-ghost" aria-label="关闭设置">✕</button>
      </form>
    </header>
    <div class="dialog-body">
      <fieldset class="setting-fieldset">
        <legend>外观主题</legend>
        <div class="radio-row">
          <div class="radio-item">
            <input
              id="theme-system"
              type="radio"
              name="color-scheme-pref"
              value="system"
              :checked="schemePref === 'system'"
              @change="onSchemeChange('system')"
            />
            <label for="theme-system">跟随系统（当前{{ systemIsDark ? '深色' : '浅色' }}）</label>
          </div>
          <div class="radio-item">
            <input
              id="theme-light"
              type="radio"
              name="color-scheme-pref"
              value="light"
              :checked="schemePref === 'light'"
              @change="onSchemeChange('light')"
            />
            <label for="theme-light">浅色模式</label>
          </div>
          <div class="radio-item">
            <input
              id="theme-dark"
              type="radio"
              name="color-scheme-pref"
              value="dark"
              :checked="schemePref === 'dark'"
              @change="onSchemeChange('dark')"
            />
            <label for="theme-dark">深色模式</label>
          </div>
        </div>
      </fieldset>

      <div class="setting-group">
        <label for="setting-topk">知识库检索返回条数（Top-K）：<strong>{{ props.topK }}</strong> 条</label>
        <input
          id="setting-topk"
          name="top_k"
          type="range"
          min="3"
          max="12"
          step="1"
          :value="props.topK"
          @input="emit('update:topK', Number(($event.target as HTMLInputElement).value))"
        />
        <span class="hint">每次开启“法规知识库”问答时召回并送入大模型的参考法条数量（推荐 6 条）。</span>
      </div>

      <div class="setting-group" style="margin-top: 1.2rem">
        <label for="setting-srv-url">后端服务器地址（手机 App 必填，网页同源可留空）</label>
        <div style="display: flex; gap: 0.5rem; flex-wrap: wrap">
          <input
            id="setting-srv-url"
            v-model="serverUrl"
            type="url"
            placeholder="http://192.168.69.236:8090"
            style="flex: 1; min-width: 210px; padding: 0.5rem 0.75rem; border-radius: 10px; border: 1px solid var(--border-strong); background: var(--bg-page)"
            @change="applyServerUrl"
          />
          <button type="button" class="btn" @click="resetServerUrl">恢复默认</button>
        </div>
        <span class="hint">Android / iOS 原生壳默认连接实验室内网 <code>http://192.168.69.236:8090</code>。</span>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.settings-dialog {
  max-width: 500px;
}
.setting-fieldset {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.9rem 1rem;
  margin: 0 0 1.25rem;
}
.setting-fieldset legend {
  font-weight: 600;
  font-size: 0.9rem;
  padding: 0 0.35rem;
}
.radio-row {
  display: flex;
  flex-direction: column;
  gap: 0.55rem;
  margin-top: 0.3rem;
}
.radio-item {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.setting-group {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}
.setting-group label {
  font-size: 0.9rem;
}
.hint {
  font-size: 0.8rem;
  color: var(--text-muted);
}
</style>
