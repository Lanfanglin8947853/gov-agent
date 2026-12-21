<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  apiFetch,
  apiUrl,
  getToken,
  isNativeShell,
  setToken,
  streamCompletion,
  type AgentStepItem,
  type ChatMessage,
  type ChatSummary,
  type GovReportItem,
  type KbInfo,
  type ModelItem,
  type SourceItem,
  type UserInfo,
} from './api'
import AdminDialog from './components/AdminDialog.vue'
import EvalDialog from './components/EvalDialog.vue'
import KbDialog from './components/KbDialog.vue'
import LoginView from './components/LoginView.vue'
import MobileAppDialog from './components/MobileAppDialog.vue'
import PresetsDialog from './components/PresetsDialog.vue'
import ReportCard from './components/ReportCard.vue'
import RoutingDialog from './components/RoutingDialog.vue'
import SettingsDialog from './components/SettingsDialog.vue'
import { openModal } from './utils/dialog'

interface UploadedAttachment {
  id: string
  name: string
  kind: 'image' | 'table'
  url: string
}

const appName = ref('政务智能助手')
const user = ref<UserInfo | null>(null)
const authChecked = ref(false)

// 布局状态（窄屏手机端默认收起侧栏，改为抽屉滑出）
const isNarrow = ref(typeof window !== 'undefined' ? window.innerWidth <= 860 : false)
const sidebarOpen = ref(!isNarrow.value)
const isNativeApp = isNativeShell()
const models = ref<ModelItem[]>([])
const selectedModel = ref<string>('auto')
const routeStrategy = ref<string>('cascade')
const useLanggraph = ref(true)
const kbInfo = ref<KbInfo>({ ready: false })

// 会话与消息
const chats = ref<ChatSummary[]>([])
const chatFilter = ref('')
const currentChatId = ref<string | null>(null)
const messages = ref<ChatMessage[]>([])
const feedRef = ref<HTMLElement | null>(null)

// 重命名与删除确认弹窗
const editingChatId = ref<string | null>(null)
const editingTitle = ref('')
const pendingDeleteChat = ref<ChatSummary | null>(null)
const deleteDialogRef = ref<HTMLDialogElement | null>(null)

// 输入框与参数
const composerFormRef = ref<HTMLFormElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
const cameraInputRef = ref<HTMLInputElement | null>(null)
const draft = ref('')
const attachments = ref<UploadedAttachment[]>([])
const uploadingFile = ref(false)
const agentMode = ref(true)
const useKb = ref(true)
const thinking = ref(false)
const topK = ref(6)
const isStreaming = ref(false)
let abortCtrl: AbortController | null = null

// 右侧参考条文抽屉
const drawerOpen = ref(false)
const drawerSources = ref<SourceItem[]>([])
const activeCiteIdx = ref<number | null>(null)

// 子弹窗引用
const kbDialogRef = ref<InstanceType<typeof KbDialog> | null>(null)
const evalDialogRef = ref<InstanceType<typeof EvalDialog> | null>(null)
const routingDialogRef = ref<InstanceType<typeof RoutingDialog> | null>(null)
const presetsDialogRef = ref<InstanceType<typeof PresetsDialog> | null>(null)
const mobileDialogRef = ref<InstanceType<typeof MobileAppDialog> | null>(null)
const adminDialogRef = ref<InstanceType<typeof AdminDialog> | null>(null)
const settingsDialogRef = ref<InstanceType<typeof SettingsDialog> | null>(null)

// 中文输入法防误触时间戳
let lastCompEndAt: number | null = null
let renameCompEndAt: number | null = null

interface DemoCardItem {
  tag: string
  title: string
  prompt: string
  kb: boolean
  agent: boolean
  sampleId?: string
  sampleName?: string
}

const DEMO_PROMPTS: DemoCardItem[] = [
  {
    tag: '📊 政务专报生成（对标梅州烟草报表）',
    title: '烟草专卖零售许可与市场监管月度专报',
    prompt:
      '请查询2026年度烟草专卖零售许可与市场监管月度统计表（tobacco_retail_gov），核算全年新办与延续许可证总数、中小学周边禁入驳回总数、查处案件总数及网办率走势，并生成一份可视化政务研判专报。',
    kb: true,
    agent: true,
  },
  {
    tag: '📈 12345 热线数据分析与督办出表',
    title: '六大类民生诉求满意率与短板研判',
    prompt:
      '请聚合分析2026年度12345政务便民热线工单统计表（hotline_12345）各诉求类别的总受理量、按期办结率与满意率，识别最需重点督办的短板领域，并生成交互式研判专报。',
    kb: true,
    agent: true,
  },
  {
    tag: '🔍 多模态看图初审 + 法规联动',
    title: '《食品经营许可证》申请表扫描件合规核验',
    prompt:
      '请识别这张《食品经营许可证》新办申请表中的全部关键字段，以2026年12月10日为受理日期逐项核查是否存在漏填、过期或未签章问题，并检索《行政许可法》说明申请材料不齐全时应在几日内一次性告知补正。',
    kb: true,
    agent: true,
    sampleId: 'sample_food_permit',
    sampleName: 'food_permit_application.png',
  },
  {
    tag: '⚖️ 执法数据计算 + 法条溯源',
    title: '各部门首违不罚占比与复议纠错率监督',
    prompt:
      '请查询2026年度各部门行政执法统计表（admin_penalty_2026），精确计算各部门“首违不罚”占处罚总数的比例及行政复议纠错率，检索《行政处罚法》首违不罚条款依据，并生成监督研判专报。',
    kb: true,
    agent: true,
  },
  {
    tag: '🏢 多模态证照核验',
    title: '企业《营业执照》副本主体资格状态核查',
    prompt:
      '请提取这张营业执照中的所有登记字段（名称、统一社会信用代码、法定代表人、注册资本、营业期限、住所），并按当前日期（2026年12月）核查该企业营业期限是否已届满。',
    kb: true,
    agent: true,
    sampleId: 'sample_biz_license',
    sampleName: 'business_license_sample.png',
  },
  {
    tag: '🛡️ 幻觉拦截测试（虚构条号）',
    title: '核查《行政处罚法》第120条真伪',
    prompt: '《中华人民共和国行政处罚法》第一百二十条规定了什么内容？请先核查知识库再回答。',
    kb: true,
    agent: true,
  },
]

const currentModelObj = computed(() =>
  selectedModel.value === 'auto' ? undefined : models.value.find((m) => m.id === selectedModel.value),
)

const STRATEGY_OPTS = [
  { id: 'cascade', label: '混合级联（推荐 · 失败升级）' },
  { id: 'rule', label: '规则特征路由（零延迟）' },
  { id: 'llm_router', label: '4B 小模型分类器路由' },
  { id: 'always_large', label: '基线：全用 32B 主力' },
  { id: 'always_small', label: '基线：全用 4B 轻量' },
]

const filteredChats = computed(() => {
  const q = chatFilter.value.trim().toLowerCase()
  if (!q) return chats.value
  return chats.value.filter((c) => c.title.toLowerCase().includes(q))
})

const canSend = computed(() => !isStreaming.value && !uploadingFile.value && draft.value.trim().length > 0)

function formatJson(obj: unknown): string {
  if (!obj) return '{}'
  try {
    return JSON.stringify(obj, null, 2)
  } catch {
    return String(obj)
  }
}

async function initPublicConfig() {
  try {
    const cfg = await apiFetch<{ app_name: string; default_model: string; default_strategy?: string }>('/api/config')
    appName.value = cfg.app_name || '政务智能助手'
    if (cfg.default_model) selectedModel.value = cfg.default_model
    if (cfg.default_strategy) routeStrategy.value = cfg.default_strategy
    document.title = appName.value
  } catch {}
}

async function bootstrapWorkspace() {
  await Promise.all([loadModels(), loadKbInfo(), loadChats()])
}

async function loadModels() {
  try {
    const list = await apiFetch<ModelItem[]>('/api/models')
    models.value = list
    if (selectedModel.value !== 'auto' && !list.some((m) => m.id === selectedModel.value)) {
      selectedModel.value = 'auto'
    }
  } catch {}
}

async function loadKbInfo() {
  try {
    kbInfo.value = await apiFetch<KbInfo>('/api/kb/info')
  } catch {}
}

async function loadChats() {
  try {
    chats.value = await apiFetch<ChatSummary[]>('/api/chats')
  } catch {}
}

async function selectChat(chatId: string) {
  if (isStreaming.value) return
  if (isNarrow.value) sidebarOpen.value = false
  try {
    const detail = await apiFetch<{ id: string; title: string; messages: ChatMessage[] }>(`/api/chats/${chatId}`)
    currentChatId.value = detail.id
    messages.value = detail.messages
    const lastWithSrc = [...detail.messages].reverse().find((m) => m.meta?.sources?.length)
    if (lastWithSrc?.meta?.sources?.length) {
      drawerSources.value = lastWithSrc.meta.sources
      activeCiteIdx.value = null
    } else {
      drawerSources.value = []
      drawerOpen.value = false
    }
    await scrollToBottom()
  } catch {}
}

function startNewChat() {
  if (isStreaming.value) return
  if (isNarrow.value) sidebarOpen.value = false
  currentChatId.value = null
  messages.value = []
  drawerSources.value = []
  drawerOpen.value = false
}

function openNavModal(fn?: () => void) {
  if (isNarrow.value) sidebarOpen.value = false
  fn?.()
}

function beginRename(c: ChatSummary) {
  editingChatId.value = c.id
  editingTitle.value = c.title
}

function onRenameKeydown(e: KeyboardEvent, c: ChatSummary) {
  if (e.key === 'Escape') {
    editingChatId.value = null
    return
  }
  if (e.key === 'Enter') {
    e.preventDefault()
    if (e.isComposing || e.keyCode === 229) return
    if (renameCompEndAt !== null && Math.abs(e.timeStamp - renameCompEndAt) < 50) return
    void saveRename(c)
  }
}

async function saveRename(c: ChatSummary) {
  const title = editingTitle.value.trim()
  editingChatId.value = null
  if (!title || title === c.title) return
  try {
    await apiFetch(`/api/chats/${c.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    })
    c.title = title
  } catch {}
}

function askDeleteChat(c: ChatSummary) {
  pendingDeleteChat.value = c
  openModal(deleteDialogRef.value)
}

async function onDeleteDialogClose() {
  const dlg = deleteDialogRef.value
  if (!dlg) return
  const choice = dlg.returnValue
  dlg.returnValue = ''
  const target = pendingDeleteChat.value
  pendingDeleteChat.value = null
  if (choice !== 'confirm' || !target) return
  try {
    await apiFetch(`/api/chats/${target.id}`, { method: 'DELETE' })
    chats.value = chats.value.filter((x) => x.id !== target.id)
    if (currentChatId.value === target.id) {
      startNewChat()
    }
  } catch {}
}

function logout() {
  setToken(null)
  user.value = null
  startNewChat()
  chats.value = []
}

// 图片与数据表格（.xlsx/.xls/.csv）上传及手机相机直拍
function pickAttachment() {
  fileInputRef.value?.click()
}

function pickCamera() {
  cameraInputRef.value?.click()
}

function isSupportedAttachment(f: File): boolean {
  if (f.type.startsWith('image/')) return true
  const low = f.name.toLowerCase()
  return low.endsWith('.csv') || low.endsWith('.xlsx') || low.endsWith('.xls')
}

async function uploadFiles(files: FileList | File[]) {
  const arr = Array.from(files).filter(isSupportedAttachment)
  if (!arr.length) return
  uploadingFile.value = true
  try {
    for (const file of arr.slice(0, 6 - attachments.value.length)) {
      const fd = new FormData()
      fd.append('file', file)
      const res = await apiFetch<UploadedAttachment>('/api/files', {
        method: 'POST',
        body: fd,
      })
      attachments.value.push(res)
    }
  } catch (err) {
    alert(err instanceof Error ? err.message : '附件上传失败')
  } finally {
    uploadingFile.value = false
    if (fileInputRef.value) fileInputRef.value.value = ''
    if (cameraInputRef.value) cameraInputRef.value.value = ''
  }
}

function onPaste(e: ClipboardEvent) {
  const items = e.clipboardData?.items
  if (!items) return
  const imgs: File[] = []
  for (const it of items) {
    if (it.type.startsWith('image/')) {
      const f = it.getAsFile()
      if (f) imgs.push(f)
    }
  }
  if (imgs.length) {
    void uploadFiles(imgs)
  }
}

function removeAttachment(id: string) {
  attachments.value = attachments.value.filter((x) => x.id !== id)
}

// 中文输入法安全的 Enter 提交
function onCompEnd(e: CompositionEvent) {
  lastCompEndAt = e.timeStamp
}

function onRenameCompEnd(e: CompositionEvent) {
  renameCompEndAt = e.timeStamp
}

function onComposerKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    if (e.isComposing || e.keyCode === 229) return
    if (lastCompEndAt !== null && Math.abs(e.timeStamp - lastCompEndAt) < 50) return
    if (canSend.value) {
      composerFormRef.value?.requestSubmit()
    }
  }
}

async function scrollToBottom() {
  await nextTick()
  if (feedRef.value) {
    feedRef.value.scrollTop = feedRef.value.scrollHeight
  }
}

function applyDemoPrompt(item: DemoCardItem) {
  useKb.value = item.kb
  agentMode.value = item.agent
  attachments.value = item.sampleId
    ? [{ id: item.sampleId, name: item.sampleName || item.sampleId, kind: 'image', url: `/api/files/${item.sampleId}` }]
    : []
  draft.value = item.prompt
  void sendMessage()
}

function onPresetLaunch(payload: { prompt: string; sampleId?: string; sampleTitle?: string; sampleUrl?: string }) {
  if (isStreaming.value) return
  agentMode.value = true
  useKb.value = true
  attachments.value = payload.sampleId
    ? [
        {
          id: payload.sampleId,
          name: payload.sampleTitle || payload.sampleId,
          kind: 'image',
          url: payload.sampleUrl || `/api/files/${payload.sampleId}`,
        },
      ]
    : []
  draft.value = payload.prompt
  void sendMessage()
}

function tryEvalQuestion(q: string) {
  startNewChat()
  useKb.value = true
  draft.value = q
  void sendMessage()
}

function stopStream() {
  abortCtrl?.abort()
}

async function sendMessage() {
  const content = draft.value.trim()
  if (!content || isStreaming.value) return

  const imgItems = attachments.value.filter((x) => x.kind === 'image')
  const tblItems = attachments.value.filter((x) => x.kind === 'table')
  const imgIds = imgItems.map((x) => x.id)
  const fileIds = tblItems.map((x) => x.id)
  const fileBadges = tblItems.map((x) => ({ id: x.id, name: x.name }))

  draft.value = ''
  attachments.value = []

  const userMsg: ChatMessage = {
    id: `u_${Date.now()}`,
    role: 'user',
    content,
    meta: { images: imgIds, files: fileBadges },
  }
  const asstMsg: ChatMessage = {
    id: `a_${Date.now()}`,
    role: 'assistant',
    content: '',
    meta: {
      model: selectedModel.value,
      model_name: selectedModel.value === 'auto' ? '🔀 自动路由判定中…' : currentModelObj.value?.name || selectedModel.value,
      use_kb: useKb.value,
      agent_mode: agentMode.value,
      agent_steps: [],
      reports: [],
      sources: [],
      verify: [],
      steps: [],
      reasoning: '',
    },
    statusText: '正在路由规划与准备请求…',
    streaming: true,
  }
  messages.value.push(userMsg, asstMsg)
  const liveAsst = messages.value[messages.value.length - 1]
  isStreaming.value = true
  abortCtrl = new AbortController()
  await scrollToBottom()

  try {
    await streamCompletion(
      {
        chat_id: currentChatId.value,
        model: selectedModel.value,
        route_strategy: routeStrategy.value,
        use_langgraph: useLanggraph.value,
        content,
        images: imgIds,
        files: fileIds,
        use_kb: useKb.value,
        agent_mode: agentMode.value,
        thinking: thinking.value,
        top_k: topK.value,
      },
      (ev) => {
        const type = ev.type as string
        if (type === 'meta') {
          currentChatId.value = ev.chat_id as string
          liveAsst.id = ev.message_id as string
          liveAsst.meta.model = ev.model as string
          liveAsst.meta.model_name = ev.model_name as string
          liveAsst.meta.initial_model = ev.initial_model as string
          liveAsst.meta.route_reason = ev.route_reason as string
          liveAsst.meta.strategy = ev.strategy as string
          liveAsst.meta.orchestration = ev.orchestration as string
          liveAsst.meta.difficulty = ev.difficulty as string
          liveAsst.meta.intent = ev.intent as string
          liveAsst.meta.agent_mode = Boolean(ev.agent_mode)
        } else if (type === 'escalation') {
          liveAsst.meta.escalated = true
          liveAsst.meta.escalation_reason = ev.reason as string
          liveAsst.meta.model = ev.to_model as string
          liveAsst.meta.model_name = ev.to_model_name as string
          liveAsst.meta.orchestration = ev.orchestration as string
          liveAsst.meta.route_reason = `质量门控升级：${ev.from_model_name} → ${ev.to_model_name}（${ev.reason}）`
          liveAsst.content = ''
          liveAsst.meta.reports = []
          liveAsst.meta.verify = []
          liveAsst.statusText = `⬆️ 触发质量门控失败升级：正在转交 ${ev.to_model_name} 重新生成…`
          void scrollToBottom()
        } else if (type === 'status') {
          liveAsst.statusText = ev.text as string
        } else if (type === 'agent_step') {
          const list = liveAsst.meta.agent_steps || (liveAsst.meta.agent_steps = [])
          const stepNo = ev.step as number
          if (ev.phase === 'start') {
            list.push({
              step: stepNo,
              tool: ev.tool as string,
              label: ev.label as string,
              args: (ev.args as Record<string, unknown>) || {},
              running: true,
            })
          } else {
            const existing = list.find((s) => s.step === stepNo)
            const updated: AgentStepItem = {
              step: stepNo,
              tool: ev.tool as string,
              label: ev.label as string,
              args: (ev.args as Record<string, unknown>) || existing?.args || {},
              ok: Boolean(ev.ok),
              time: ev.time as number,
              summary: ev.summary as string,
              output: ev.output as string,
              running: false,
            }
            if (existing) Object.assign(existing, updated)
            else list.push(updated)
          }
          void scrollToBottom()
        } else if (type === 'report') {
          const reps = liveAsst.meta.reports || (liveAsst.meta.reports = [])
          reps.push(ev.report as GovReportItem)
          void scrollToBottom()
        } else if (type === 'sources') {
          const srcs = (ev.sources as SourceItem[]) || []
          liveAsst.meta.sources = srcs
          liveAsst.meta.steps = (ev.steps as string[]) || []
          liveAsst.meta.retrieval_mode = ev.mode as string
          liveAsst.meta.retrieval_time = ev.time as number
          if (srcs.length) {
            drawerSources.value = srcs
            activeCiteIdx.value = null
            if (!isNarrow.value) drawerOpen.value = true
          }
        } else if (type === 'reasoning') {
          liveAsst.meta.reasoning = (liveAsst.meta.reasoning || '') + (ev.text as string)
          void scrollToBottom()
        } else if (type === 'content') {
          liveAsst.statusText = ''
          liveAsst.content += ev.text as string
          void scrollToBottom()
        } else if (type === 'verify') {
          liveAsst.meta.verify = ev.items as never
        } else if (type === 'error') {
          liveAsst.statusText = ''
          if (!liveAsst.content) liveAsst.content = ev.message as string
        } else if (type === 'done') {
          liveAsst.meta.usage = ev.usage as never
          liveAsst.statusText = ''
          liveAsst.streaming = false
        }
      },
      abortCtrl.signal,
    )
  } catch (err) {
    if ((err as Error)?.name === 'AbortError') {
      liveAsst.content += '\n\n*（已手动停止生成）*'
    } else {
      liveAsst.content = liveAsst.content || `请求出错：${(err as Error).message}`
    }
  } finally {
    liveAsst.statusText = ''
    liveAsst.streaming = false
    isStreaming.value = false
    abortCtrl = null
    await loadChats()
    await scrollToBottom()
  }
}

function openSourcesDrawer(sources: SourceItem[] | undefined, highlightIdx: number | null = null) {
  if (!sources?.length) return
  drawerSources.value = sources
  activeCiteIdx.value = highlightIdx
  drawerOpen.value = true
  if (highlightIdx != null) {
    void nextTick(() => {
      document.getElementById(`cite-card-${highlightIdx}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    })
  }
}

function onMarkdownClick(e: MouseEvent, msg: ChatMessage) {
  const target = (e.target as HTMLElement | null)?.closest('.cite-badge') as HTMLButtonElement | null
  if (!target) return
  const idx = Number(target.value)
  if (idx >= 1 && msg.meta.sources?.length) {
    openSourcesDrawer(msg.meta.sources, idx - 1)
  }
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {}
}

function verifyBadgeClass(status: string) {
  if (status === 'verified') return 'pill-ok'
  if (status === 'not_found') return 'pill-err'
  return 'pill-warn'
}

function verifyIcon(status: string) {
  if (status === 'verified') return '✅'
  if (status === 'not_found') return '❌'
  return '⚠️'
}

function syncViewportMode() {
  const narrow = window.innerWidth <= 860
  if (narrow && !isNarrow.value) {
    sidebarOpen.value = false
  }
  isNarrow.value = narrow
}

onMounted(async () => {
  window.addEventListener('resize', syncViewportMode)
  window.addEventListener('auth-expired', () => {
    user.value = null
  })
  await initPublicConfig()
  if (getToken()) {
    try {
      user.value = await apiFetch<UserInfo>('/api/auth/me')
      await bootstrapWorkspace()
    } catch {
      user.value = null
    }
  }
  authChecked.value = true
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', syncViewportMode)
})

async function onLoggedIn(u: UserInfo) {
  user.value = u
  await bootstrapWorkspace()
}
</script>

<template>
  <div v-if="!authChecked" class="boot-loading">正在加载…</div>

  <LoginView v-else-if="!user" :app-name="appName" @logged-in="onLoggedIn" />

  <div v-else class="workspace" @dragover.prevent @drop.prevent="$event.dataTransfer?.files && uploadFiles($event.dataTransfer.files)">
    <div
      v-if="isNarrow && (sidebarOpen || (drawerOpen && drawerSources.length))"
      class="mobile-backdrop"
      aria-hidden="true"
      @click="sidebarOpen = false; drawerOpen = false"
    ></div>

    <!-- 左侧栏：仿 Open WebUI 导航与会话列表 -->
    <aside v-show="sidebarOpen" class="sidebar" aria-label="会话与功能导航">
      <div class="sb-top">
        <button type="button" class="new-chat-btn" @click="startNewChat">
          <span class="logo-dot" aria-hidden="true">🏛️</span>
          <span class="truncate">新建对话</span>
          <span class="plus-icon" aria-hidden="true">＋</span>
        </button>
        <button type="button" class="btn btn-ghost icon-btn" aria-label="收起侧边栏" @click="sidebarOpen = false">
          ⇤
        </button>
      </div>

      <nav class="sb-nav" aria-label="核心模块">
        <button type="button" class="nav-item" @click="openNavModal(() => routingDialogRef?.show())">
          <span>🔀 路由与计费看板</span>
          <span class="pill pill-ok">M4</span>
        </button>
        <button type="button" class="nav-item" @click="openNavModal(() => presetsDialogRef?.show())">
          <span>📂 政务数据与材料示例</span>
          <span class="pill">M3</span>
        </button>
        <button type="button" class="nav-item" @click="openNavModal(() => kbDialogRef?.show())">
          <span>📚 法规知识库</span>
          <span v-if="kbInfo.ready" class="pill">{{ kbInfo.laws }}部</span>
        </button>
        <button type="button" class="nav-item" @click="openNavModal(() => evalDialogRef?.show())">
          <span>📊 评测与消融看板</span>
          <span class="pill">M2</span>
        </button>
        <button type="button" class="nav-item" @click="openNavModal(() => adminDialogRef?.show())">
          <span>🛠️ 模型与系统管理</span>
          <span class="pill">{{ models.filter((m) => m.online).length }}/{{ models.length }}在线</span>
        </button>
        <button v-if="!isNativeApp" type="button" class="nav-item" @click="openNavModal(() => mobileDialogRef?.show())">
          <span>📱 iOS / 安卓手机端</span>
          <span class="pill pill-ok">App</span>
        </button>
      </nav>

      <search class="sb-search">
        <label for="chat-history-filter" class="visually-hidden">搜索历史对话</label>
        <input
          id="chat-history-filter"
          v-model="chatFilter"
          name="chat_search"
          type="search"
          placeholder="搜索历史对话…"
          autocorrect="off"
          spellcheck="false"
        />
      </search>

      <div class="sb-list">
        <div v-if="!filteredChats.length" class="sb-empty">暂无对话记录</div>
        <div
          v-for="c in filteredChats"
          :key="c.id"
          class="chat-row"
          :class="{ active: c.id === currentChatId }"
        >
          <template v-if="editingChatId === c.id">
            <label :for="`rename-${c.id}`" class="visually-hidden">修改会话标题</label>
            <input
              :id="`rename-${c.id}`"
              v-model="editingTitle"
              class="rename-input"
              type="text"
              maxlength="60"
              @compositionend="onRenameCompEnd"
              @keydown="onRenameKeydown($event, c)"
              @blur="saveRename(c)"
            />
          </template>
          <template v-else>
            <button type="button" class="chat-select-btn truncate" @click="selectChat(c.id)">
              {{ c.title }}
            </button>
            <div class="row-actions">
              <button type="button" class="row-act-btn" aria-label="重命名对话" @click.stop="beginRename(c)">✎</button>
              <button type="button" class="row-act-btn" aria-label="删除对话" @click.stop="askDeleteChat(c)">🗑</button>
            </div>
          </template>
        </div>
      </div>

      <footer class="sb-user">
        <div class="user-badge min0">
          <div class="avatar" aria-hidden="true">{{ user.username.slice(0, 1).toUpperCase() }}</div>
          <div class="min0">
            <div class="uname truncate">{{ user.username }}</div>
            <div class="urole">{{ user.role === 'admin' ? '管理员' : '内网用户' }}</div>
          </div>
        </div>
        <div class="user-btns">
          <button type="button" class="btn btn-ghost icon-btn" aria-label="偏好设置" @click="settingsDialogRef?.show()">
            ⚙️
          </button>
          <button type="button" class="btn btn-ghost icon-btn" aria-label="退出登录" @click="logout">
            退出
          </button>
        </div>
      </footer>
    </aside>

    <!-- 中间主对话工作区 -->
    <div class="main-col">
      <header class="topbar">
        <div class="topbar-left">
          <button
            v-if="!sidebarOpen"
            type="button"
            class="btn btn-ghost icon-btn"
            aria-label="展开侧边栏"
            @click="sidebarOpen = true"
          >
            ⇥
          </button>

          <div class="model-picker">
            <label for="active-model-select" class="visually-hidden">选择推理模型或自动路由</label>
            <select id="active-model-select" v-model="selectedModel" name="model">
              <option value="auto">🔀 自动路由（智能分级 + 失败升级）</option>
              <option v-for="m in models" :key="m.id" :value="m.id">
                {{ m.online ? '●' : '○' }} {{ m.name }} — {{ m.role }}
              </option>
            </select>
            <template v-if="selectedModel === 'auto'">
              <label for="route-strategy-select" class="visually-hidden">选择路由策略</label>
              <select id="route-strategy-select" v-model="routeStrategy" name="route_strategy" class="strategy-select">
                <option v-for="st in STRATEGY_OPTS" :key="st.id" :value="st.id">{{ st.label }}</option>
              </select>
            </template>
            <template v-else-if="currentModelObj">
              <span class="pill" :class="currentModelObj.online ? 'pill-ok' : 'pill-warn'">
                {{ currentModelObj.online ? '在线' : '离线' }}
              </span>
              <span v-if="currentModelObj.tools" class="pill">🤖 工具编排</span>
            </template>
          </div>
        </div>

        <div class="topbar-right">
          <button v-if="!isNativeApp" type="button" class="btn btn-ghost top-desk-btn" @click="mobileDialogRef?.show()">
            📱 手机端
          </button>
          <button type="button" class="btn btn-ghost top-desk-btn" @click="routingDialogRef?.show()">
            🔀 路由看板
          </button>
          <button type="button" class="btn btn-ghost top-desk-btn" @click="presetsDialogRef?.show()">
            📂 示例库
          </button>
          <button type="button" class="btn btn-ghost top-desk-btn" @click="evalDialogRef?.show()">
            📊 评测看板
          </button>
          <button type="button" class="btn btn-ghost top-desk-btn" @click="kbDialogRef?.show()">
            📚 {{ kbInfo.ready ? `${kbInfo.laws}部法规` : '知识库' }}
          </button>
          <button
            v-if="drawerSources.length"
            type="button"
            class="btn"
            :class="{ 'btn-primary': drawerOpen }"
            @click="drawerOpen = !drawerOpen"
          >
            📑 条文({{ drawerSources.length }})
          </button>
        </div>
      </header>

      <!-- 消息流 / 欢迎界面 -->
      <main ref="feedRef" class="chat-feed">
        <div v-if="!messages.length" class="welcome-wrap">
          <div class="welcome-hero">
            <div class="hero-icon" aria-hidden="true">🏛️</div>
            <h1>{{ appName }}</h1>
            <p>
              多模型协同政务智能体（<strong>Qwen3-32B-AWQ</strong> 主控编排 + <strong>Qwen3-VL-4B</strong> 多模态核验）·
              连接 <strong>{{ kbInfo.ready ? `${kbInfo.laws} 部法律法规（${kbInfo.articles} 条）` : '权威法规库' }}</strong>，支持数据分析、专报出表（网页/Excel/Word）、材料初审与法条防幻觉核验。
            </p>
          </div>

          <div class="prompt-grid">
            <button
              v-for="(item, idx) in DEMO_PROMPTS"
              :key="idx"
              type="button"
              class="prompt-card"
              @click="applyDemoPrompt(item)"
            >
              <span class="pill">{{ item.tag }}</span>
              <strong>{{ item.title }}</strong>
              <span class="prompt-desc">{{ item.prompt }}</span>
            </button>
          </div>
        </div>

        <div v-else class="msg-container">
          <article v-for="m in messages" :key="m.id" class="msg-turn" :class="`turn-${m.role}`">
            <template v-if="m.role === 'user'">
              <div class="user-bubble">
                <div v-if="m.meta?.images?.length" class="msg-images">
                  <a
                    v-for="fid in m.meta.images"
                    :key="fid"
                    :href="apiUrl(`/api/files/${fid}`)"
                    target="_blank"
                    rel="noopener"
                  >
                    <img :src="apiUrl(`/api/files/${fid}`)" alt="会话附加材料图片" width="200" height="140" loading="lazy" />
                  </a>
                </div>
                <div v-if="m.meta?.files?.length" class="msg-files">
                  <a
                    v-for="f in m.meta.files"
                    :key="f.id"
                    :href="apiUrl(`/api/files/${f.id}`)"
                    target="_blank"
                    rel="noopener"
                    download
                    class="file-pill-link"
                  >
                    📊 {{ f.name }}
                  </a>
                </div>
                <div class="user-text">{{ m.content }}</div>
              </div>
            </template>

            <template v-else>
              <div class="asst-header">
                <span class="asst-avatar" aria-hidden="true">⚖️</span>
                <strong>{{ m.meta.model_name || m.meta.model || '智能助手' }}</strong>
                <span v-if="m.meta.escalated" class="pill pill-warn">⬆️ 失败升级</span>
                <span v-if="m.meta.route_reason" class="pill">🧭 {{ m.meta.route_reason }}</span>
                <span v-if="m.meta.orchestration === 'langgraph'" class="pill pill-ok">
                  🕸️ LangGraph 状态图<template v-if="m.meta.agent_steps?.length">（{{ m.meta.agent_steps.length }} 步）</template>
                </span>
                <span v-else-if="m.meta.agent_mode" class="pill pill-ok">
                  🤖 Agent 编排<template v-if="m.meta.agent_steps?.length">（{{ m.meta.agent_steps.length }} 步）</template>
                </span>
                <span class="pill" :class="m.meta.use_kb ? 'pill-ok' : 'pill-warn'">
                  {{ m.meta.use_kb ? '📚 法规库开启' : '💬 法规库关闭' }}
                </span>
              </div>

              <div class="asst-body">
                <!-- 阶段三：Agent 多工具执行步骤非排他折叠组 -->
                <div
                  v-if="m.meta.agent_steps?.length"
                  class="agent-trace-group"
                  aria-label="Agent 工具调用执行轨迹"
                >
                  <details
                    v-for="st in m.meta.agent_steps"
                    :key="st.step"
                    class="agent-step-details"
                  >
                    <summary>
                      <span class="step-idx">步骤 {{ st.step }}</span>
                      <span class="step-lbl">{{ st.label }}</span>
                      <span v-if="st.running" class="step-summary step-run">⏳ 正在执行…</span>
                      <span v-else class="step-summary" :class="st.ok === false ? 'step-err' : 'step-ok'">
                        {{ st.ok === false ? '❌' : '✅' }} {{ st.summary }}
                      </span>
                      <span v-if="st.time != null" class="step-time">{{ st.time }}s</span>
                    </summary>
                    <div class="step-payload">
                      <div class="payload-caption">调用参数（<code>{{ st.tool }}</code>）：</div>
                      <pre
                        role="region"
                        :aria-label="`步骤 ${st.step} ${st.label} 调用参数`"
                        tabindex="0"
                        class="step-code-pre"
                      ><code>{{ formatJson(st.args) }}</code></pre>
                      <template v-if="st.output">
                        <div class="payload-caption">工具返回摘要：</div>
                        <pre
                          role="region"
                          :aria-label="`步骤 ${st.step} ${st.label} 返回结果`"
                          tabindex="0"
                          class="step-code-pre"
                        ><code>{{ st.output }}</code></pre>
                      </template>
                    </div>
                  </details>
                </div>

                <!-- 经典单轮 RAG 检索轨迹折叠栏（当未走 Agent 工具步时展示） -->
                <details v-else-if="m.meta.steps?.length" class="trace-box">
                  <summary>
                    ⚙️ 检索与执行过程（{{ m.meta.retrieval_mode || 'RAG' }}
                    <template v-if="m.meta.retrieval_time != null"> · {{ m.meta.retrieval_time }}s</template>）
                  </summary>
                  <ol class="step-list">
                    <li v-for="(st, i) in m.meta.steps" :key="i">{{ st }}</li>
                  </ol>
                </details>

                <!-- 深度思考过程折叠栏 -->
                <details v-if="m.meta.reasoning" class="trace-box" :open="m.streaming && !m.content">
                  <summary>🧠 深度思考过程</summary>
                  <pre
                    role="region"
                    aria-label="模型深度思考内容"
                    tabindex="0"
                    class="reasoning-pre"
                  ><code>{{ m.meta.reasoning }}</code></pre>
                </details>

                <!-- 阶段三：内嵌交互式 ECharts 政务研判专报卡片 -->
                <ReportCard v-for="rep in m.meta.reports" :key="rep.id" :report="rep" />

                <div v-if="m.statusText" class="live-status" role="status" aria-live="polite">
                  <span class="pulse-dot" aria-hidden="true"></span>
                  {{ m.statusText }}
                </div>

                <div
                  v-if="m.content"
                  class="md-body"
                  v-safe-html="{ text: m.content, maxCite: m.meta.sources?.length || 0 }"
                  @click="onMarkdownClick($event, m)"
                ></div>

                <!-- 法条引用核验结果条 -->
                <div v-if="m.meta.verify?.length" class="verify-strip" aria-label="法条引用核验结果">
                  <span class="verify-label">法条核验：</span>
                  <span
                    v-for="(v, vi) in m.meta.verify"
                    :key="vi"
                    class="pill"
                    :class="verifyBadgeClass(v.status)"
                  >
                    {{ verifyIcon(v.status) }} 《{{ v.law }}》{{ v.article }} · {{ v.note }}
                  </span>
                </div>

                <!-- 运行指标与操作栏 -->
                <footer v-if="!m.streaming" class="telemetry-bar">
                  <div class="tele-metrics" v-if="m.meta.usage?.total_time != null">
                    <span v-if="m.meta.usage.tool_steps">🔧 工具 {{ m.meta.usage.tool_steps }} 步</span>
                    <span>⏱ 首字 {{ m.meta.usage.ttft }}s</span>
                    <span v-if="m.meta.usage.tokens_per_s">⚡ {{ m.meta.usage.tokens_per_s }} tok/s</span>
                    <span>总耗时 {{ m.meta.usage.total_time }}s</span>
                    <span>Tokens {{ m.meta.usage.prompt_tokens }}/{{ m.meta.usage.completion_tokens }}</span>
                    <span>💰 Token ¥{{ (m.meta.usage.cost ?? 0).toFixed(5) }}</span>
                    <span v-if="m.meta.usage.gpu_cost != null">🖥️ GPU ¥{{ m.meta.usage.gpu_cost.toFixed(5) }}</span>
                  </div>
                  <div class="tele-actions">
                    <button type="button" class="mini-btn" @click="copyText(m.content)">复制</button>
                    <button
                      v-if="m.meta.sources?.length"
                      type="button"
                      class="mini-btn active-link"
                      @click="openSourcesDrawer(m.meta.sources, null)"
                    >
                      📚 参考条文 ({{ m.meta.sources.length }})
                    </button>
                  </div>
                </footer>
              </div>
            </template>
          </article>
        </div>
      </main>

      <!-- 底部输入栏：仿 Open WebUI 悬浮圆角输入框 -->
      <div class="composer-wrap">
        <form ref="composerFormRef" class="composer-card" @submit.prevent="sendMessage">
          <div v-if="attachments.length" class="upload-strip">
            <template v-for="att in attachments" :key="att.id">
              <div v-if="att.kind === 'image'" class="upload-thumb">
                <img :src="apiUrl(att.url)" :alt="att.name" width="60" height="60" />
                <button type="button" class="rm-img" :aria-label="`移除图片 ${att.name}`" @click="removeAttachment(att.id)">
                  ✕
                </button>
              </div>
              <div v-else class="upload-file-chip">
                <span>📊 {{ att.name }}</span>
                <button
                  type="button"
                  class="rm-file-btn"
                  :aria-label="`移除表格 ${att.name}`"
                  @click="removeAttachment(att.id)"
                >
                  ✕
                </button>
              </div>
            </template>
          </div>

          <label for="chat-composer-input" class="visually-hidden">输入法律咨询、材料审核或政务数据分析指令</label>
          <div class="growable-textarea" :data-replicated-value="draft">
            <textarea
              id="chat-composer-input"
              v-model="draft"
              name="message"
              class="composer-textarea"
              placeholder="输入政务研判、法规查询或材料审核需求；支持上传图片与 Excel/CSV 表格（Enter 发送，Shift + Enter 换行）…"
              @compositionend="onCompEnd"
              @keydown="onComposerKeydown"
              @paste="onPaste"
            ></textarea>
          </div>

          <div class="composer-bar">
            <div class="composer-tools">
              <input
                ref="fileInputRef"
                type="file"
                accept="image/png,image/jpeg,image/webp,image/bmp,image/gif,.csv,.xlsx,.xls"
                multiple
                class="visually-hidden"
                @change="($event.target as HTMLInputElement).files && uploadFiles(($event.target as HTMLInputElement).files!)"
              />
              <input
                ref="cameraInputRef"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                capture="environment"
                class="visually-hidden"
                @change="($event.target as HTMLInputElement).files && uploadFiles(($event.target as HTMLInputElement).files!)"
              />
              <button type="button" class="tool-chip" :disabled="uploadingFile" @click="pickAttachment">
                📎 {{ uploadingFile ? '上传中…' : '附件' }}
              </button>
              <button type="button" class="tool-chip" :disabled="uploadingFile" @click="pickCamera">
                📷 拍照审表
              </button>

              <button type="button" class="tool-chip" @click="presetsDialogRef?.show()">
                📂 示例库
              </button>

              <span class="toggle-wrap">
                <input id="chk-agent-mode" v-model="agentMode" type="checkbox" name="agent_mode" class="visually-hidden" />
                <label for="chk-agent-mode" class="tool-chip" :class="{ 'chip-on': agentMode }">
                  🤖 Agent 工具：{{ agentMode ? '开启' : '关闭' }}
                </label>
              </span>

              <span class="toggle-wrap" v-if="agentMode">
                <input id="chk-langgraph" v-model="useLanggraph" type="checkbox" name="use_langgraph" class="visually-hidden" />
                <label for="chk-langgraph" class="tool-chip" :class="{ 'chip-on': useLanggraph }">
                  🕸️ LangGraph 编排：{{ useLanggraph ? '开启' : '关闭' }}
                </label>
              </span>

              <span class="toggle-wrap">
                <input id="chk-use-kb" v-model="useKb" type="checkbox" name="use_kb" class="visually-hidden" />
                <label for="chk-use-kb" class="tool-chip" :class="{ 'chip-on': useKb }">
                  📚 法规库：{{ useKb ? '开启' : '关闭' }}
                </label>
              </span>

              <span class="toggle-wrap">
                <input id="chk-thinking" v-model="thinking" type="checkbox" name="thinking" class="visually-hidden" />
                <label for="chk-thinking" class="tool-chip" :class="{ 'chip-on': thinking }">
                  🧠 深度思考：{{ thinking ? '开启' : '关闭' }}
                </label>
              </span>
            </div>

            <div>
              <button v-if="isStreaming" type="button" class="btn btn-danger" @click="stopStream">⏹ 停止生成</button>
              <button v-else type="submit" class="btn btn-primary" :disabled="!canSend">发送 ↑</button>
            </div>
          </div>
        </form>
        <div class="disclaimer">
          阶段三提示：开启“Agent 工具”后，模型可自动调用法规检索、安全计算器、SQL/Python 统计沙箱、专报出表（ECharts/网页/Excel/Word）与多模态视觉审核工具。
        </div>
      </div>
    </div>

    <!-- 右侧栏：参考法条原文与溯源抽屉 -->
    <aside v-if="drawerOpen && drawerSources.length" class="cite-drawer" aria-label="参考法条原文面板">
      <header class="drawer-head">
        <h2>📑 参考条文依据（{{ drawerSources.length }}）</h2>
        <button type="button" class="btn btn-ghost icon-btn" aria-label="关闭参考条文面板" @click="drawerOpen = false">
          ✕
        </button>
      </header>
      <div class="drawer-list">
        <article
          v-for="(s, idx) in drawerSources"
          :id="`cite-card-${idx}`"
          :key="idx"
          class="source-card"
          :class="{ highlighted: activeCiteIdx === idx }"
        >
          <div class="sc-head">
            <span class="sc-badge">[{{ idx + 1 }}]</span>
            <strong>《{{ s.law }}》{{ s.article }}</strong>
          </div>
          <div class="sc-meta">
            <span>{{ s.chapter }} {{ s.section }}</span>
            <span>版本 {{ s.version_date }} · 相关度 {{ s.score }}</span>
          </div>
          <pre class="sc-text">{{ s.text }}</pre>
        </article>
      </div>
    </aside>

    <!-- 删除会话确认模态框 -->
    <dialog
      ref="deleteDialogRef"
      v-bind="{ closedby: 'any' }"
      aria-labelledby="del-chat-title"
      class="confirm-dialog"
      @close="onDeleteDialogClose"
    >
      <header class="dialog-head">
        <h1 id="del-chat-title">确认删除对话？</h1>
      </header>
      <div class="dialog-body">
        <p style="margin-top: 0">
          删除“<strong>{{ pendingDeleteChat?.title }}</strong>”后无法恢复。
        </p>
        <form method="dialog" class="confirm-actions">
          <button type="submit" value="cancel" class="btn" autofocus>取消</button>
          <button type="submit" value="confirm" class="btn btn-danger">确认删除</button>
        </form>
      </div>
    </dialog>

    <!-- 功能模态框 -->
    <MobileAppDialog ref="mobileDialogRef" />
    <RoutingDialog ref="routingDialogRef" />
    <PresetsDialog ref="presetsDialogRef" @launch-task="onPresetLaunch" />
    <KbDialog ref="kbDialogRef" :kb-info="kbInfo" />
    <EvalDialog ref="evalDialogRef" @try-question="tryEvalQuestion" />
    <AdminDialog
      ref="adminDialogRef"
      :models="models"
      :is-admin="user.role === 'admin'"
      @refresh-models="loadModels"
      @reload-kb="loadKbInfo"
    />
    <SettingsDialog ref="settingsDialogRef" v-model:top-k="topK" />
  </div>
</template>

<style scoped>
.boot-loading {
  height: 100%;
  display: grid;
  place-items: center;
  color: var(--text-muted);
}

.workspace {
  display: flex;
  height: 100%;
  overflow: hidden;
}

/* 左侧边栏 */
.sidebar {
  width: 268px;
  flex-shrink: 0;
  background: var(--bg-sidebar);
  border-inline-end: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 0.7rem;
  gap: 0.55rem;
}
.sb-top {
  display: flex;
  align-items: center;
  gap: 0.4rem;
}
.new-chat-btn {
  flex: 1;
  min-inline-size: 0;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.55rem 0.75rem;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: var(--bg-page);
  cursor: pointer;
  font-weight: 600;
}
.new-chat-btn:hover {
  background: var(--bg-hover);
}
.plus-icon {
  margin-inline-start: auto;
  color: var(--text-muted);
}
.icon-btn {
  padding: 0.45rem 0.6rem;
}
.sb-nav {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.nav-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.48rem 0.65rem;
  border-radius: 10px;
  border: 0;
  background: transparent;
  cursor: pointer;
  font-size: 0.86rem;
  text-align: left;
}
.nav-item:hover {
  background: var(--bg-hover);
}
.sb-search input {
  width: 100%;
  padding: 0.45rem 0.7rem;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg-page);
  font-size: 0.85rem;
}
.sb-list {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.sb-empty {
  padding: 1.2rem 0.5rem;
  text-align: center;
  font-size: 0.82rem;
  color: var(--text-muted);
}
.chat-row {
  display: flex;
  align-items: center;
  border-radius: 10px;
  min-inline-size: 0;
}
.chat-row:hover {
  background: var(--bg-hover);
}
.chat-row.active {
  background: var(--bg-active);
}
.chat-select-btn {
  flex: 1;
  min-inline-size: 0;
  border: 0;
  background: transparent;
  padding: 0.5rem 0.65rem;
  text-align: left;
  font-size: 0.86rem;
  cursor: pointer;
}
.row-actions {
  display: none;
  padding-inline-end: 0.35rem;
  gap: 2px;
}
.chat-row:hover .row-actions,
.chat-row:focus-within .row-actions {
  display: flex;
}
.row-act-btn {
  border: 0;
  background: transparent;
  cursor: pointer;
  padding: 0.2rem 0.32rem;
  border-radius: 6px;
  color: var(--text-sub);
  font-size: 0.8rem;
}
.row-act-btn:hover {
  background: var(--bg-page);
}
.rename-input {
  width: 100%;
  margin: 0.25rem 0.4rem;
  padding: 0.3rem 0.5rem;
  border-radius: 7px;
  border: 1px solid var(--brand);
  background: var(--bg-page);
  font-size: 0.86rem;
}
.sb-user {
  border-top: 1px solid var(--border);
  padding-top: 0.55rem;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
}
.min0 {
  min-inline-size: 0;
}
.user-badge {
  display: flex;
  align-items: center;
  gap: 0.55rem;
}
.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: var(--brand);
  color: var(--brand-fg);
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 0.85rem;
  flex-shrink: 0;
}
.uname {
  font-size: 0.86rem;
  font-weight: 600;
}
.urole {
  font-size: 0.72rem;
  color: var(--text-muted);
}
.user-btns {
  display: flex;
  align-items: center;
  gap: 2px;
}

/* 中间主栏 */
.main-col {
  flex: 1;
  min-inline-size: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg-page);
}
.topbar {
  height: 56px;
  padding: 0 1rem;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  flex-shrink: 0;
}
.topbar-left,
.topbar-right,
.model-picker {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.model-picker select {
  padding: 0.38rem 0.7rem;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg-elevated);
  font-weight: 600;
  font-size: 0.88rem;
  max-width: 280px;
}
.model-picker .strategy-select {
  font-weight: 500;
  font-size: 0.82rem;
  max-width: 210px;
}

.chat-feed {
  flex: 1;
  overflow-y: auto;
  padding: 1.25rem 1.25rem 0.5rem;
}

/* 欢迎空状态 */
.welcome-wrap {
  max-width: 840px;
  margin: 3.5vh auto 2rem;
}
.welcome-hero {
  text-align: center;
  margin-bottom: 1.6rem;
}
.hero-icon {
  font-size: 2.4rem;
  margin-bottom: 0.3rem;
}
.welcome-hero h1 {
  margin: 0 0 0.4rem;
  font-size: 1.55rem;
}
.welcome-hero p {
  margin: 0 auto;
  max-width: 680px;
  color: var(--text-sub);
  font-size: 0.9rem;
}
.prompt-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 0.75rem;
}
.prompt-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.38rem;
  padding: 0.88rem 1rem;
  border-radius: 14px;
  border: 1px solid var(--border);
  background: var(--bg-elevated);
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}
.prompt-card:hover {
  border-color: var(--brand);
  background: var(--bg-hover);
}
.prompt-desc {
  font-size: 0.8rem;
  color: var(--text-sub);
  line-height: 1.48;
}

/* 对话消息流 */
.msg-container {
  max-width: 850px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 1.35rem;
  padding-bottom: 1rem;
}
.turn-user {
  display: flex;
  justify-content: flex-end;
}
.user-bubble {
  max-width: 82%;
  padding: 0.7rem 1rem;
  border-radius: 18px 18px 4px 18px;
  background: var(--bg-user-msg);
  border: 1px solid var(--border);
}
.user-text {
  white-space: pre-wrap;
  word-break: break-word;
}
.msg-images {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.msg-images img {
  height: auto;
  max-height: 150px;
  max-width: 220px;
  border-radius: 10px;
  object-fit: cover;
  border: 1px solid var(--border);
}
.msg-files {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 0.45rem;
}
.file-pill-link {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.22rem 0.6rem;
  border-radius: 8px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  color: var(--brand);
  font-size: 0.78rem;
  text-decoration: none;
  font-weight: 500;
}

.asst-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
  margin-bottom: 0.45rem;
  font-size: 0.88rem;
}
.asst-avatar {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: var(--brand-soft);
  display: inline-grid;
  place-items: center;
  font-size: 0.9rem;
}
.asst-body {
  padding-inline-start: 2rem;
}

/* 阶段三：Agent 多工具调用步骤折叠组（遵循 modern-web-guidance accordion & html 规范） */
.agent-trace-group {
  display: flex;
  flex-direction: column;
  gap: 0.38rem;
  margin-bottom: 0.7rem;
}
.agent-step-details {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
  font-size: 0.81rem;
}
.agent-step-details > summary {
  list-style: none;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.55ch;
  padding: 0.45rem 0.72rem;
  cursor: pointer;
}
.agent-step-details > summary::-webkit-details-marker {
  display: none;
}
.agent-step-details > summary::before {
  content: "";
  inline-size: 0.9em;
  block-size: 0.9em;
  flex-shrink: 0;
  background-color: currentColor;
  mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath fill='black' d='M3.2 5.3a.75.75 0 0 1 1.06-.05L8 8.63l3.74-3.38a.75.75 0 1 1 1.01 1.11l-4.25 3.84a.75.75 0 0 1-1 0L3.25 6.36a.75.75 0 0 1-.05-1.06Z'/%3E%3C/svg%3E") no-repeat center / contain;
  rotate: -90deg;
}
.agent-step-details[open] > summary::before {
  rotate: 0deg;
}
.agent-step-details::details-content {
  interpolate-size: allow-keywords;
  overflow: clip;
  contain: layout;
}
.agent-step-details:not([open])::details-content {
  block-size: 0;
}
@media (prefers-reduced-motion: no-preference) {
  .agent-step-details > summary::before {
    transition: rotate 0.2s;
  }
  .agent-step-details::details-content {
    transition: block-size, content-visibility, display;
    transition-duration: 0.24s;
    transition-timing-function: ease-in-out;
    transition-behavior: allow-discrete;
  }
}
.step-idx {
  font-weight: 700;
  color: var(--brand);
  background: var(--brand-soft);
  padding: 0.08rem 0.42rem;
  border-radius: 6px;
  font-size: 0.74rem;
}
.step-lbl {
  font-weight: 600;
  color: var(--text-main);
}
.step-summary {
  color: var(--text-sub);
  margin-inline-start: 0.25rem;
}
.step-run {
  color: var(--brand);
}
.step-err {
  color: var(--err);
}
.step-time {
  margin-inline-start: auto;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  font-size: 0.75rem;
}
.step-payload {
  border-top: 1px solid var(--border);
  padding: 0.55rem 0.75rem;
  background: var(--bg-page);
  border-radius: 0 0 10px 10px;
}
.payload-caption {
  font-size: 0.75rem;
  color: var(--text-muted);
  margin: 0.2rem 0 0.25rem;
}
.step-code-pre {
  margin: 0 0 0.45rem;
  padding: 0.5rem 0.65rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg-elevated);
  max-height: 190px;
  overflow: auto;
  font-size: 0.76rem;
  line-height: 1.48;
  white-space: pre-wrap;
  word-break: break-word;
}
.step-code-pre:last-child {
  margin-bottom: 0;
}

.trace-box {
  margin-bottom: 0.6rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
  padding: 0.4rem 0.75rem;
  font-size: 0.82rem;
}
.trace-box summary {
  cursor: pointer;
  color: var(--text-sub);
  font-weight: 500;
}
.step-list {
  margin: 0.45rem 0 0.2rem;
  padding-inline-start: 1.25rem;
  color: var(--text-sub);
}
.reasoning-pre {
  margin: 0.45rem 0 0.2rem;
  white-space: pre-wrap;
  font-family: inherit;
  color: var(--text-sub);
  max-height: 220px;
  overflow-y: auto;
}
.reasoning-pre code {
  font-family: inherit;
}
.live-status {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  font-size: 0.85rem;
  color: var(--text-sub);
  padding: 0.25rem 0;
}
.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--brand);
  animation: pulse 1.1s infinite ease-in-out;
}
@keyframes pulse {
  0%,
  100% {
    opacity: 0.35;
  }
  50% {
    opacity: 1;
  }
}

.verify-strip {
  margin-top: 0.75rem;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem;
}
.verify-label {
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--text-sub);
}

.telemetry-bar {
  margin-top: 0.65rem;
  padding-top: 0.5rem;
  border-top: 1px dashed var(--border);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.76rem;
  color: var(--text-muted);
}
.tele-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
}
.tele-actions {
  display: flex;
  gap: 0.4rem;
}
.mini-btn {
  border: 1px solid var(--border);
  background: transparent;
  border-radius: 7px;
  padding: 0.18rem 0.55rem;
  font-size: 0.76rem;
  cursor: pointer;
  color: var(--text-sub);
}
.mini-btn:hover {
  background: var(--bg-hover);
}
.active-link {
  color: var(--brand);
  border-color: var(--brand);
}

/* 底部输入区 */
.composer-wrap {
  padding: 0.5rem 1.25rem 0.85rem;
  max-width: 890px;
  width: 100%;
  margin: 0 auto;
}
.composer-card {
  background: var(--bg-composer);
  border: 1px solid var(--border-strong);
  border-radius: 20px;
  padding: 0.65rem 0.85rem;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.05);
}
.composer-card:focus-within {
  border-color: var(--brand);
}
.upload-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.45rem;
}
.upload-thumb {
  position: relative;
  width: 60px;
  height: 60px;
}
.upload-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 10px;
  border: 1px solid var(--border);
}
.rm-img {
  position: absolute;
  top: -6px;
  right: -6px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  border: 0;
  background: var(--err);
  color: #fff;
  font-size: 0.7rem;
  cursor: pointer;
}
.upload-file-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.3rem 0.6rem;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--bg-page);
  font-size: 0.8rem;
  font-weight: 500;
}
.rm-file-btn {
  border: 0;
  background: transparent;
  color: var(--err);
  cursor: pointer;
  padding: 0 0.15rem;
  font-size: 0.8rem;
}
.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-top: 0.35rem;
}
.composer-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.38rem;
}
.tool-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  padding: 0.28rem 0.62rem;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg-page);
  color: var(--text-sub);
  font-size: 0.78rem;
  font-weight: 500;
  cursor: pointer;
  user-select: none;
}
.tool-chip:hover {
  background: var(--bg-hover);
}
.chip-on {
  background: var(--brand-soft);
  color: var(--brand);
  border-color: var(--brand);
}
.toggle-wrap input:focus-visible + .tool-chip {
  outline: 2px solid var(--brand);
  outline-offset: 2px;
}
.disclaimer {
  margin-top: 0.45rem;
  text-align: center;
  font-size: 0.73rem;
  color: var(--text-muted);
}

/* 右侧参考条文面板 */
.cite-drawer {
  width: 360px;
  flex-shrink: 0;
  border-inline-start: 1px solid var(--border);
  background: var(--bg-sidebar);
  display: flex;
  flex-direction: column;
}
.drawer-head {
  height: 56px;
  padding: 0 1rem;
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.drawer-head h2 {
  margin: 0;
  font-size: 0.95rem;
}
.drawer-list {
  flex: 1;
  overflow-y: auto;
  padding: 0.85rem;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.source-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.8rem 0.9rem;
  background: var(--bg-page);
}
.source-card.highlighted {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px var(--brand-soft);
}
.sc-head {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  font-size: 0.9rem;
}
.sc-badge {
  color: var(--brand);
  font-weight: 700;
}
.sc-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 0.75rem;
  color: var(--text-muted);
  margin: 0.3rem 0 0.5rem;
}
.sc-text {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
  font-size: 0.85rem;
  line-height: 1.62;
}

.confirm-dialog {
  max-width: 400px;
}
.confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.55rem;
  margin-top: 1.1rem;
}

/* 移动端与原生 App 全屏触控及安全区适配（遵循 form-factor-adaptation 与 responsive-design） */
.workspace {
  height: 100%;
  height: 100dvh;
  position: relative;
}
.topbar {
  min-block-size: calc(56px + env(safe-area-inset-top, 0px));
  height: auto;
  padding-top: env(safe-area-inset-top, 0px);
  padding-bottom: 0.3rem;
}
.composer-wrap {
  padding-bottom: max(0.75rem, env(safe-area-inset-bottom, 0px));
  padding-inline: max(0.85rem, env(safe-area-inset-left, 0px)) max(0.85rem, env(safe-area-inset-right, 0px));
}
.mobile-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(1.5px);
  z-index: 40;
}

@media (max-width: 860px) {
  .sidebar {
    position: fixed;
    inset-block: 0;
    inset-inline-start: 0;
    z-index: 50;
    width: min(286px, 84vw);
    padding-top: max(0.75rem, env(safe-area-inset-top, 0px));
    padding-bottom: max(0.75rem, env(safe-area-inset-bottom, 0px));
    box-shadow: 12px 0 32px rgba(0, 0, 0, 0.25);
  }
  .top-desk-btn {
    display: none;
  }
  .model-picker {
    flex-wrap: wrap;
    min-inline-size: 0;
  }
  .model-picker select {
    max-width: min(200px, 52vw);
    font-size: 0.82rem;
  }
  .model-picker .strategy-select {
    max-width: min(145px, 38vw);
    font-size: 0.78rem;
  }
  .chat-feed {
    padding: 0.9rem 0.75rem 0.4rem;
  }
  .asst-body {
    padding-inline-start: 0.25rem;
  }
  .user-bubble {
    max-width: 92%;
  }
  .cite-drawer {
    position: fixed;
    inset-inline: 0;
    inset-block-end: 0;
    z-index: 50;
    width: 100%;
    max-height: 76dvh;
    border-inline-start: 0;
    border-top: 1px solid var(--border-strong);
    border-radius: 18px 18px 0 0;
    padding-bottom: env(safe-area-inset-bottom, 0px);
    box-shadow: 0 -12px 32px rgba(0, 0, 0, 0.24);
  }
}
</style>
