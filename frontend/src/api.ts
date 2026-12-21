export interface UserInfo {
  id: string
  username: string
  role: string
}

export interface ModelItem {
  id: string
  name: string
  role: string
  vision: boolean
  tools?: boolean
  thinking: boolean
  online: boolean
  price_in?: number
  price_out?: number
}

export interface SourceItem {
  law: string
  article: string
  chapter?: string
  section?: string
  version_date: string
  text: string
  score: number
  file?: string
}

export interface VerifyItem {
  law: string
  article: string
  status: 'verified' | 'unretrieved' | 'not_found' | 'unknown_law'
  note: string
  text?: string
}

export interface UsageInfo {
  prompt_tokens?: number
  completion_tokens?: number
  ttft?: number
  total_time?: number
  tokens_per_s?: number
  cost?: number
  token_cost?: number
  gpu_cost?: number
  router_cost?: number
  tool_steps?: number
  escalated?: boolean
  orchestration?: string
  strategy?: string
}

export interface AgentStepItem {
  step: number
  tool: string
  label: string
  args?: Record<string, unknown>
  ok?: boolean
  time?: number
  summary?: string
  output?: string
  running?: boolean
}

export interface GovReportKpi {
  label: string
  value: string
  note?: string
}

export interface GovReportItem {
  id: string
  title: string
  subtitle: string
  created_at: string
  kpis: GovReportKpi[]
  chart_type: string
  echarts_option: Record<string, unknown>
  table?: {
    columns: string[]
    rows: Array<Array<string | number>>
  }
  findings?: string[]
  recommendations?: string[]
  view_url: string
  excel_url: string
  word_url: string
}

export interface FileBadge {
  id: string
  name: string
}

export interface BuiltinDatasetItem {
  table: string
  title: string
  description: string
  rows: number
  columns: string[]
  excel_url: string
}

export interface BuiltinSampleItem {
  id: string
  filename: string
  title: string
  desc: string
  suggested_prompt: string
  url: string
}

export interface Stage3Presets {
  datasets: BuiltinDatasetItem[]
  samples: BuiltinSampleItem[]
}

export interface MessageMeta {
  model?: string
  model_name?: string
  initial_model?: string
  route_reason?: string
  strategy?: string
  orchestration?: string
  difficulty?: string
  intent?: string
  escalated?: boolean
  escalation_reason?: string
  use_kb?: boolean
  agent_mode?: boolean
  agent_steps?: AgentStepItem[]
  reports?: GovReportItem[]
  sources?: SourceItem[]
  verify?: VerifyItem[]
  steps?: string[]
  retrieval_mode?: string
  retrieval_time?: number
  reasoning?: string
  usage?: UsageInfo
  images?: string[]
  files?: FileBadge[]
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  meta: MessageMeta
  created_at?: number
  statusText?: string
  streaming?: boolean
}

export interface ChatSummary {
  id: string
  title: string
  updated_at: number
}

export interface KbInfo {
  ready: boolean
  laws?: number
  articles?: number
  built_at?: string
  source?: string
  commit?: string
  categories?: Record<string, number>
}

export const DEFAULT_NATIVE_SERVER = 'http://192.168.69.236:8090'

export function isNativeShell(): boolean {
  if (typeof window === 'undefined') return false
  const cap = (window as unknown as { Capacitor?: { isNativePlatform?: () => boolean } }).Capacitor
  if (cap?.isNativePlatform?.()) return true
  return window.location.protocol === 'capacitor:'
}

export function getServerBase(): string {
  try {
    const saved = (localStorage.getItem('gov_server_url') || '').trim().replace(/\/+$/, '')
    if (saved) return saved
  } catch {}
  return isNativeShell() ? DEFAULT_NATIVE_SERVER : ''
}

export function setServerBase(url: string) {
  try {
    const clean = url.trim().replace(/\/+$/, '')
    if (clean) localStorage.setItem('gov_server_url', clean)
    else localStorage.removeItem('gov_server_url')
  } catch {}
}

export function apiUrl(path: string): string {
  if (!path) return ''
  if (/^https?:\/\//i.test(path) || path.startsWith('data:') || path.startsWith('blob:')) {
    return path
  }
  const base = getServerBase()
  return base ? `${base}${path.startsWith('/') ? path : `/${path}`}` : path
}

export function getToken(): string | null {
  try {
    return localStorage.getItem('gov_token')
  } catch {
    return null
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem('gov_token', token)
    else localStorage.removeItem('gov_token')
  } catch {}
}

export async function apiFetch<T = unknown>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {})
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(apiUrl(url), { ...init, headers })
  if (res.status === 401) {
    setToken(null)
    window.dispatchEvent(new Event('auth-expired'))
  }
  if (!res.ok) {
    let detail = `请求失败 (${res.status})`
    try {
      const data = await res.json()
      detail = data.detail || data.msg || detail
    } catch {}
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export interface StreamChatParams {
  chat_id: string | null
  model: string | null
  route_strategy: string
  use_langgraph: boolean
  content: string
  images: string[]
  files: string[]
  use_kb: boolean
  agent_mode: boolean
  thinking: boolean
  top_k: number
}

export async function streamCompletion(
  params: StreamChatParams,
  onEvent: (ev: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const token = getToken()
  const res = await fetch(apiUrl('/api/chat/completions'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(params),
    signal,
  })
  if (res.status === 401) {
    setToken(null)
    window.dispatchEvent(new Event('auth-expired'))
    throw new Error('登录已失效，请重新登录')
  }
  if (!res.ok || !res.body) {
    let detail = `请求失败 (${res.status})`
    try {
      const d = await res.json()
      detail = d.detail || detail
    } catch {}
    throw new Error(detail)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let sep: number
    while ((sep = buffer.indexOf('\n\n')) !== -1) {
      const rawBlock = buffer.slice(0, sep)
      buffer = buffer.slice(sep + 2)
      for (const line of rawBlock.split('\n')) {
        if (line.startsWith('data:')) {
          const jsonStr = line.slice(5).trim()
          if (jsonStr) {
            onEvent(JSON.parse(jsonStr))
          }
        }
      }
    }
  }
}
