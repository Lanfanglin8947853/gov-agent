<script setup lang="ts">
import { computed, ref } from 'vue'
import { apiFetch, apiUrl, isNativeShell } from '../api'
import { openModal } from '../utils/dialog'

interface MobileDistInfo {
  app_name: string
  server_url: string
  android_ready: boolean
  android_size_mb: number
  android_download_url: string
  ios_profile_url: string
  ios_pwa_supported: boolean
  capacitor_ios_project: boolean
}

const dialogRef = ref<HTMLDialogElement | null>(null)
const info = ref<MobileDistInfo | null>(null)
const loading = ref(false)
const copied = ref(false)

const sharePortalUrl = computed(() => {
  if (info.value?.server_url) return info.value.server_url
  return typeof window !== 'undefined' ? window.location.origin : 'http://192.168.69.236:8090'
})

async function fetchInfo() {
  loading.value = true
  try {
    info.value = await apiFetch<MobileDistInfo>('/api/mobile/info')
  } catch {
  } finally {
    loading.value = false
  }
}

async function show() {
  openModal(dialogRef.value)
  await fetchInfo()
}

async function copyUrl() {
  try {
    await navigator.clipboard.writeText(sharePortalUrl.value)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 2000)
  } catch {}
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="mobile-dlg-title" class="mobile-dialog">
    <header class="dialog-head">
      <div>
        <h1 id="mobile-dlg-title">📱 iOS 与 Android 手机客户端安装中心</h1>
        <p class="sub-note">
          手机连接实验室 Wi-Fi 或校园网 VPN 后，即可安装并直接调用本地大模型集群（对话、拍照审证照、交互式政务专报）。
        </p>
      </div>
      <form method="dialog">
        <button type="submit" class="btn btn-ghost" aria-label="关闭手机客户端窗口">✕</button>
      </form>
    </header>

    <div class="dialog-body">
      <div class="url-banner">
        <div class="url-text">
          <span class="url-lbl">手机浏览器访问地址：</span>
          <code>{{ sharePortalUrl }}</code>
        </div>
        <button type="button" class="btn" @click="copyUrl">
          {{ copied ? '✅ 已复制地址' : '📋 复制链接发手机' }}
        </button>
      </div>

      <div v-if="isNativeShell()" class="native-active-tip">
        ✅ 当前您已运行在原生客户端壳容器内。
      </div>

      <div class="plat-grid">
        <!-- Android 客户端卡片 -->
        <section class="plat-card" aria-labelledby="plat-android-h">
          <div class="plat-head">
            <span class="plat-icon" aria-hidden="true">🤖</span>
            <div>
              <h2 id="plat-android-h">Android 原生客户端（.apk）</h2>
              <span class="pill" :class="info?.android_ready ? 'pill-ok' : 'pill-warn'">
                {{
                  loading
                    ? '检查中…'
                    : info?.android_ready
                      ? `已就绪 · ${info.android_size_mb} MB`
                      : '待构建同步'
                }}
              </span>
            </div>
          </div>

          <ol class="step-ol">
            <li>安卓手机连入实验室 Wi-Fi（或开启学校 VPN）；</li>
            <li>用手机系统浏览器打开上方地址（避免用微信直接点 APK 被拦截）；</li>
            <li>点击下方按钮下载并允许安装，桌面即生成独立“政务智能助手”App。</li>
          </ol>

          <div class="plat-actions">
            <a
              v-if="info?.android_ready"
              :href="apiUrl('/api/mobile/android.apk')"
              target="_blank"
              rel="noopener"
              download
              class="btn btn-primary full-btn"
            >
              📥 下载 Android 安装包（.apk）
            </a>
            <span v-else class="hint-txt">安装包构建同步后即可在此一键下载。</span>
          </div>
        </section>

        <!-- iOS 客户端卡片 -->
        <section class="plat-card" aria-labelledby="plat-ios-h">
          <div class="plat-head">
            <span class="plat-icon" aria-hidden="true">🍎</span>
            <div>
              <h2 id="plat-ios-h">iOS 客户端（iPhone / iPad）</h2>
              <span class="pill pill-ok">免 Mac 签名 · 无 7 天过期限制</span>
            </div>
          </div>

          <ol class="step-ol">
            <li>
              <strong>方式一（Safari 添加主屏幕 · 最快）</strong>：用 iPhone 自带 <strong>Safari</strong> 打开上方地址 →
              点击底部分享图标 → 选择<strong>“添加到主屏幕”</strong>，即刻生成无地址栏全屏独立 App；
            </li>
            <li>
              <strong>方式二（iOS 官方配置描述文件一键生成）</strong>：在 Safari 点击下方按钮下载描述文件 →
              打开手机<strong>“设置 → 已下载描述文件 → 安装”</strong>，自动在桌面生成全屏客户端图标；
            </li>
            <li>
              <strong>原生工程源码</strong>：项目已同步包含 <code>frontend/ios</code> Capacitor Xcode 工程与 GitHub Actions
              macOS 云端 <code>.ipa</code> 构建流水线。
            </li>
          </ol>

          <div class="plat-actions">
            <a
              :href="apiUrl(`/api/mobile/ios.mobileconfig?server_url=${encodeURIComponent(sharePortalUrl)}`)"
              target="_blank"
              rel="noopener"
              class="btn btn-primary full-btn"
            >
              📲 安装 iOS 桌面客户端描述文件
            </a>
          </div>
        </section>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.mobile-dialog {
  max-width: min(820px, 95vw);
}
.sub-note {
  margin: 0.25rem 0 0;
  font-size: 0.8rem;
  color: var(--text-sub);
}
.url-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.65rem;
  padding: 0.75rem 0.95rem;
  border-radius: 12px;
  border: 1px solid var(--brand);
  background: var(--brand-soft);
  margin-bottom: 1rem;
}
.url-text {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.4rem;
  font-size: 0.86rem;
}
.url-lbl {
  font-weight: 600;
}
.url-text code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  background: var(--bg-page);
  padding: 0.18rem 0.5rem;
  border-radius: 6px;
  border: 1px solid var(--border);
}
.native-active-tip {
  margin-bottom: 0.9rem;
  padding: 0.55rem 0.85rem;
  border-radius: 10px;
  background: var(--ok-bg);
  color: var(--ok);
  font-size: 0.84rem;
  font-weight: 600;
}
.plat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
  gap: 0.9rem;
}
.plat-card {
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--bg-elevated);
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.7rem;
}
.plat-head {
  display: flex;
  align-items: center;
  gap: 0.7rem;
}
.plat-icon {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  display: grid;
  place-items: center;
  font-size: 1.45rem;
  flex-shrink: 0;
}
.plat-head h2 {
  margin: 0 0 0.2rem;
  font-size: 0.98rem;
}
.step-ol {
  margin: 0;
  padding-inline-start: 1.25rem;
  font-size: 0.82rem;
  color: var(--text-sub);
  line-height: 1.58;
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.plat-actions {
  margin-top: auto;
  padding-top: 0.35rem;
}
.full-btn {
  width: 100%;
  text-decoration: none;
}
.hint-txt {
  font-size: 0.8rem;
  color: var(--text-muted);
}
</style>
