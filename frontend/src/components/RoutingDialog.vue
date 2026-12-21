<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { apiFetch } from '../api'
import { openModal } from '../utils/dialog'

interface StrategyBenchRow {
  code: string
  label: string
  tasks: number
  passed: number
  pass_rate: number
  avg_fact_hit: number
  easy_pass_rate: number
  medium_pass_rate: number
  hard_pass_rate: number
  large_ratio: number
  small_ratio: number
  escalation_rate: number
  fabricated_cites: number
  avg_time_s: number
  total_token_cost: number
  total_gpu_cost: number
  cost_per_1k_cny: number
  cost_per_1k_correct_cny: number
  gpu_cost_per_1k_cny: number
  token_savings_pct: number
  gpu_savings_pct: number
}

interface Stage4EvalResp {
  ready: boolean
  generated_at?: string
  workload?: { total: number; easy: number; medium: number; hard: number }
  strategies?: StrategyBenchRow[]
  langgraph_vs_react?: {
    react_hard_pass_rate?: number
    langgraph_hard_pass_rate?: number
    react_hard_fact_hit?: number
    langgraph_hard_fact_hit?: number
    note?: string
  }
}

interface PricingModelRow {
  tier: string
  gpus: number
  gpu_share: number
  gpu_cost_per_s: number
  price_in: number
  price_out: number
  desc: string
}

interface RouterStatsResp {
  summary: {
    total?: number
    pt?: number
    ct?: number
    token_cost?: number
    gpu_cost?: number
    router_cost?: number
    escalated_cnt?: number
    avg_time?: number
  }
  by_model: Array<{
    model_id: string
    calls: number
    avg_ttft?: number
    avg_time?: number
    pt: number
    ct: number
    token_cost: number
    gpu_cost: number
  }>
  by_strategy: Array<{
    strategy: string
    calls: number
    escalated_cnt: number
    avg_time?: number
    token_cost: number
    gpu_cost: number
  }>
  by_orchestration: Array<{
    orchestration: string
    calls: number
    avg_time?: number
    token_cost: number
  }>
  recent: Array<{
    id: number
    model_id: string
    initial_model?: string
    strategy?: string
    orchestration?: string
    difficulty?: string
    scenario?: string
    route_reason?: string
    escalated?: number
    escalation_reason?: string
    prompt_tokens?: number
    completion_tokens?: number
    total_time?: number
    cost?: number
    gpu_cost?: number
    status?: string
    created_at?: number
  }>
  pricing?: {
    hardware_baseline?: { gpu_model?: string; gpu_count?: number; price_per_gpu_hour_cny?: number }
    models?: Record<string, PricingModelRow>
    auxiliary?: Record<string, { gpu_share: number; cost_per_call: number; desc: string }>
  }
}

type TabKey = 'benchmark' | 'architecture' | 'live'

const dialogRef = ref<HTMLDialogElement | null>(null)
const activeTab = ref<TabKey>('benchmark')
const loading = ref(false)
const evalData = ref<Stage4EvalResp>({ ready: false })
const liveStats = ref<RouterStatsResp | null>(null)

const benchChartEl = ref<HTMLElement | null>(null)
const livePieEl = ref<HTMLElement | null>(null)
let benchChart: echarts.ECharts | null = null
let livePieChart: echarts.ECharts | null = null
let resizeObs: ResizeObserver | null = null

const flagshipRow = computed(() => {
  const rows = evalData.value.strategies || []
  return rows.find((r) => r.code === 'S5_cascade_langgraph') || rows[rows.length - 1]
})

const pricingModelList = computed(() => {
  const m = liveStats.value?.pricing?.models || {}
  return Object.entries(m).map(([id, v]) => ({ id, ...v }))
})

function cssColors() {
  const css = getComputedStyle(document.documentElement)
  return {
    text: css.getPropertyValue('--text-main').trim() || '#111827',
    sub: css.getPropertyValue('--text-sub').trim() || '#4b5563',
    border: css.getPropertyValue('--border').trim() || '#e5e7eb',
  }
}

function renderBenchChart() {
  if (!benchChartEl.value || !evalData.value.ready || !evalData.value.strategies?.length) return
  if (!benchChart) benchChart = echarts.init(benchChartEl.value)
  const c = cssColors()
  const rows = evalData.value.strategies
  benchChart.setOption(
    {
      backgroundColor: 'transparent',
      color: ['#1d4ed8', '#0d9488', '#d97706'],
      tooltip: { trigger: 'axis' },
      legend: { bottom: 0, textStyle: { color: c.sub } },
      grid: { left: '4%', right: '5%', top: 36, bottom: 42, containLabel: true },
      xAxis: {
        type: 'category',
        data: rows.map((r) => r.label),
        axisLabel: { color: c.sub, interval: 0, rotate: 12 },
        axisLine: { lineStyle: { color: c.border } },
      },
      yAxis: [
        {
          type: 'value',
          name: '通过率 / 命中率 (%)',
          max: 100,
          nameTextStyle: { color: c.sub },
          axisLabel: { color: c.sub },
          splitLine: { lineStyle: { type: 'dashed', color: c.border } },
        },
        {
          type: 'value',
          name: '千次成本 (元)',
          nameTextStyle: { color: c.sub },
          axisLabel: { color: c.sub },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '任务完全通过率 (%)',
          type: 'bar',
          barMaxWidth: 30,
          itemStyle: { borderRadius: [5, 5, 0, 0] },
          data: rows.map((r) => Number((r.pass_rate * 100).toFixed(1))),
        },
        {
          name: '关键事实命中率 (%)',
          type: 'bar',
          barMaxWidth: 30,
          itemStyle: { borderRadius: [5, 5, 0, 0] },
          data: rows.map((r) => Number((r.avg_fact_hit * 100).toFixed(1))),
        },
        {
          name: '千次请求折算成本 (元)',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 8,
          data: rows.map((r) => Number(r.cost_per_1k_cny.toFixed(2))),
        },
      ],
    },
    true,
  )
  benchChart.resize()
}

function renderLivePie() {
  if (!livePieEl.value || !liveStats.value?.by_model?.length) return
  if (!livePieChart) livePieChart = echarts.init(livePieEl.value)
  const c = cssColors()
  livePieChart.setOption(
    {
      backgroundColor: 'transparent',
      color: ['#1d4ed8', '#0d9488', '#d97706', '#7c3aed'],
      tooltip: { trigger: 'item', formatter: '{b}: {c} 次 ({d}%)' },
      legend: { bottom: 0, textStyle: { color: c.sub } },
      series: [
        {
          name: '模型调用分布',
          type: 'pie',
          radius: ['38%', '68%'],
          itemStyle: { borderRadius: 6, borderColor: '#fff', borderWidth: 2 },
          label: { color: c.text, formatter: '{b}\n{d}%' },
          data: liveStats.value.by_model.map((m) => ({ name: m.model_id, value: m.calls })),
        },
      ],
    },
    true,
  )
  livePieChart.resize()
}

async function fetchAll() {
  loading.value = true
  try {
    const [ev, st] = await Promise.all([
      apiFetch<Stage4EvalResp>('/api/router/eval').catch(() => ({ ready: false })),
      apiFetch<RouterStatsResp>('/api/router/stats').catch(() => null),
    ])
    evalData.value = ev
    liveStats.value = st
  } finally {
    loading.value = false
    await nextTick()
    if (activeTab.value === 'benchmark') renderBenchChart()
    if (activeTab.value === 'live') renderLivePie()
  }
}

async function selectTab(k: TabKey, ev?: Event) {
  activeTab.value = k
  const el = ev?.currentTarget as HTMLElement | null
  el?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  await nextTick()
  if (k === 'benchmark') renderBenchChart()
  if (k === 'live') renderLivePie()
}

async function show() {
  openModal(dialogRef.value)
  await fetchAll()
  if (typeof ResizeObserver !== 'undefined' && !resizeObs) {
    resizeObs = new ResizeObserver(() => {
      benchChart?.resize()
      livePieChart?.resize()
    })
    if (benchChartEl.value) resizeObs.observe(benchChartEl.value)
    if (livePieEl.value) resizeObs.observe(livePieEl.value)
  }
}

function fmtTime(ts?: number) {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

onBeforeUnmount(() => {
  resizeObs?.disconnect()
  benchChart?.dispose()
  livePieChart?.dispose()
})

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="routing-dlg-title" class="routing-dialog">
    <header class="dialog-head">
      <div>
        <h1 id="routing-dlg-title">🔀 多模型路由、LangGraph 编排与双维计费看板（M4）</h1>
        <p class="sub-stat">
          覆盖规则路由、4B 分类路由、质量门控失败升级（4B → 32B）与 LangGraph 状态图编排的量化对比与实时在线审计。
        </p>
      </div>
      <div class="head-btns">
        <button type="button" class="btn" :disabled="loading" @click="fetchAll">
          {{ loading ? '刷新中…' : '刷新数据' }}
        </button>
        <form method="dialog">
          <button type="submit" class="btn btn-ghost" aria-label="关闭路由看板">✕</button>
        </form>
      </div>
    </header>

    <div class="dialog-body">
      <div class="rt-tablist" role="tablist" v-bind="{ focusgroup: 'tablist nomemory' }" aria-label="阶段四路由与计费视图">
        <button
          id="rt-tab-bench"
          type="button"
          role="tab"
          class="rt-tab"
          :aria-selected="activeTab === 'benchmark' ? 'true' : 'false'"
          v-bind="activeTab === 'benchmark' ? { focusgroupstart: '' } : {}"
          @click="selectTab('benchmark', $event)"
          @focus="selectTab('benchmark', $event)"
        >
          📈 五策略路由对比实验（M4 基准）
        </button>
        <button
          id="rt-tab-arch"
          type="button"
          role="tab"
          class="rt-tab"
          :aria-selected="activeTab === 'architecture' ? 'true' : 'false'"
          v-bind="activeTab === 'architecture' ? { focusgroupstart: '' } : {}"
          @click="selectTab('architecture', $event)"
          @focus="selectTab('architecture', $event)"
        >
          🕸️ LangGraph 状态图与双维计费表
        </button>
        <button
          id="rt-tab-live"
          type="button"
          role="tab"
          class="rt-tab"
          :aria-selected="activeTab === 'live' ? 'true' : 'false'"
          v-bind="activeTab === 'live' ? { focusgroupstart: '' } : {}"
          @click="selectTab('live', $event)"
          @focus="selectTab('live', $event)"
        >
          🧾 实时在线路由与计费日志
        </button>
      </div>

      <!-- 面板 1：五策略路由对比实验 -->
      <div
        role="tabpanel"
        aria-labelledby="rt-tab-bench"
        :tabindex="activeTab === 'benchmark' ? 0 : undefined"
        v-bind="activeTab === 'benchmark' ? {} : { hidden: 'until-found' }"
        @beforematch="selectTab('benchmark')"
      >
        <div class="panel-inner">
          <div v-if="!evalData.ready" class="empty-tip">
            阶段四路由对比实验结果（STAGE4_SUMMARY.json）尚未生成，运行评测脚本后点击“刷新数据”即可展示。
          </div>
          <template v-else>
            <div v-if="flagshipRow" class="kpi-grid">
              <div class="kpi-card">
                <div class="kpi-lbl">混合级联 + LangGraph 通过率</div>
                <div class="kpi-val">{{ (flagshipRow.pass_rate * 100).toFixed(1) }}%</div>
                <div class="kpi-note">关键事实命中率 {{ (flagshipRow.avg_fact_hit * 100).toFixed(1) }}%</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">Token 折算成本降幅（对比全用32B）</div>
                <div class="kpi-val">-{{ flagshipRow.token_savings_pct.toFixed(1) }}%</div>
                <div class="kpi-note">千次请求仅 ¥{{ flagshipRow.cost_per_1k_cny.toFixed(2) }}</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">本地 GPU 时租成本降幅</div>
                <div class="kpi-val">-{{ flagshipRow.gpu_savings_pct.toFixed(1) }}%</div>
                <div class="kpi-note">千次 GPU 折算 ¥{{ flagshipRow.gpu_cost_per_1k_cny.toFixed(2) }}</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">质量门控失败升级率</div>
                <div class="kpi-val">{{ (flagshipRow.escalation_rate * 100).toFixed(1) }}%</div>
                <div class="kpi-note">虚构法条引用 {{ flagshipRow.fabricated_cites }} 次</div>
              </div>
            </div>

            <div ref="benchChartEl" class="chart-box" role="img" aria-label="五种路由策略准确率与千次成本对比图"></div>

            <div tabindex="0" role="region" aria-labelledby="bench-tbl-cap" class="table-wrapper">
              <table class="data-tbl">
                <caption id="bench-tbl-cap" class="visually-hidden">阶段四五种多模型路由策略综合对比表</caption>
                <thead>
                  <tr>
                    <th scope="col">路由策略</th>
                    <th scope="col">总通过率</th>
                    <th scope="col">事实命中</th>
                    <th scope="col">简单/中等/复杂</th>
                    <th scope="col">4B 分流比</th>
                    <th scope="col">升级率</th>
                    <th scope="col">均耗(s)</th>
                    <th scope="col">千次Token费(¥)</th>
                    <th scope="col">千次GPU费(¥)</th>
                    <th scope="col">降本幅</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="r in evalData.strategies" :key="r.code" :class="{ 'row-hi': r.code === 'S5_cascade_langgraph' }">
                    <th scope="row">{{ r.label }}</th>
                    <td data-label="总通过率"><strong>{{ (r.pass_rate * 100).toFixed(1) }}%</strong></td>
                    <td data-label="事实命中">{{ (r.avg_fact_hit * 100).toFixed(1) }}%</td>
                    <td data-label="简单/中等/复杂">
                      {{ (r.easy_pass_rate * 100).toFixed(0) }}% / {{ (r.medium_pass_rate * 100).toFixed(0) }}% /
                      {{ (r.hard_pass_rate * 100).toFixed(0) }}%
                    </td>
                    <td data-label="4B分流比">{{ (r.small_ratio * 100).toFixed(0) }}%</td>
                    <td data-label="升级率">{{ (r.escalation_rate * 100).toFixed(1) }}%</td>
                    <td data-label="均耗(s)">{{ r.avg_time_s.toFixed(2) }}</td>
                    <td data-label="千次Token费">¥{{ r.cost_per_1k_cny.toFixed(2) }}</td>
                    <td data-label="千次GPU费">¥{{ r.gpu_cost_per_1k_cny.toFixed(2) }}</td>
                    <td data-label="降本幅">
                      <span class="pill" :class="r.token_savings_pct > 0 ? 'pill-ok' : ''">
                        {{ r.token_savings_pct >= 0 ? `-${r.token_savings_pct.toFixed(1)}%` : `+${Math.abs(r.token_savings_pct).toFixed(1)}%` }}
                      </span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>
      </div>

      <!-- 面板 2：LangGraph 编排与双维计费标准 -->
      <div
        role="tabpanel"
        aria-labelledby="rt-tab-arch"
        :tabindex="activeTab === 'architecture' ? 0 : undefined"
        v-bind="activeTab === 'architecture' ? {} : { hidden: 'until-found' }"
        @beforematch="selectTab('architecture')"
      >
        <div class="panel-inner">
          <section class="arch-box" aria-labelledby="lg-arch-h">
            <h2 id="lg-arch-h">🕸️ LangGraph 四阶段复杂政务任务状态图（解决早产参数幻觉）</h2>
            <ol class="dag-flow">
              <li>
                <strong>1. Planner 任务拆解节点</strong>
                <span>识别模态（图片/表格）、数据源与法条依赖，规划有序执行步骤。</span>
              </li>
              <li>
                <strong>2. Gatherer 受控取证节点</strong>
                <span>仅开放 OCR、法规检索、SQL/Python 取数工具，强制先采全原始数据与总计，结构性杜绝“未查先算”。</span>
              </li>
              <li>
                <strong>3. Compute &amp; Report 条件核算/出表节点</strong>
                <span>基于阶段 2 真实数据执行精确差值/占比计算，并调用 `generate_gov_report` 产出网页/Excel/Word 四件套。</span>
              </li>
              <li>
                <strong>4. Synthesizer 终局合成与核验节点</strong>
                <span>流式输出完整登记字段、分子/分母/占比与法条角标，并经 `verify_answer` 拦截任何虚构条号。</span>
              </li>
            </ol>
          </section>

          <section class="arch-box" aria-labelledby="pricing-tbl-h">
            <h2 id="pricing-tbl-h">💰 双维度模型计费与 GPU 算力折算标准（pricing.yaml）</h2>
            <p class="sub-note" v-if="liveStats?.pricing?.hardware_baseline">
              本地算力标定基准：{{ liveStats.pricing.hardware_baseline.gpu_model }} × {{ liveStats.pricing.hardware_baseline.gpu_count }}，
              折算单卡时租 ¥{{ liveStats.pricing.hardware_baseline.price_per_gpu_hour_cny }}/卡·小时。
            </p>
            <div tabindex="0" role="region" aria-labelledby="pricing-tbl-h" class="table-wrapper">
              <table class="data-tbl">
                <thead>
                  <tr>
                    <th scope="col">模型 ID</th>
                    <th scope="col">层级</th>
                    <th scope="col">占用显卡</th>
                    <th scope="col">输入单价(¥/1M)</th>
                    <th scope="col">输出单价(¥/1M)</th>
                    <th scope="col">GPU时租(¥/秒)</th>
                    <th scope="col">定位说明</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="pm in pricingModelList" :key="pm.id">
                    <th scope="row"><code>{{ pm.id }}</code></th>
                    <td data-label="层级">{{ pm.tier }}</td>
                    <td data-label="占用显卡">{{ pm.gpus }} 卡（{{ Math.round(pm.gpu_share * 100) }}%）</td>
                    <td data-label="输入单价">¥{{ pm.price_in.toFixed(2) }}</td>
                    <td data-label="输出单价">¥{{ pm.price_out.toFixed(2) }}</td>
                    <td data-label="GPU时租">¥{{ pm.gpu_cost_per_s.toFixed(5) }}</td>
                    <td data-label="定位说明">{{ pm.desc }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </div>

      <!-- 面板 3：实时在线路由与计费审计日志 -->
      <div
        role="tabpanel"
        aria-labelledby="rt-tab-live"
        :tabindex="activeTab === 'live' ? 0 : undefined"
        v-bind="activeTab === 'live' ? {} : { hidden: 'until-found' }"
        @beforematch="selectTab('live')"
      >
        <div class="panel-inner">
          <div v-if="!liveStats || !liveStats.summary.total" class="empty-tip">暂无在线调用日志记录。</div>
          <template v-else>
            <div class="kpi-grid">
              <div class="kpi-card">
                <div class="kpi-lbl">累计在线请求数</div>
                <div class="kpi-val">{{ liveStats.summary.total }} 次</div>
                <div class="kpi-note">平均耗时 {{ (liveStats.summary.avg_time || 0).toFixed(2) }}s</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">累计 Token 折算成本</div>
                <div class="kpi-val">¥{{ (liveStats.summary.token_cost || 0).toFixed(4) }}</div>
                <div class="kpi-note">总 Tokens {{ ((liveStats.summary.pt || 0) + (liveStats.summary.ct || 0)).toLocaleString() }}</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">累计 GPU 时租成本</div>
                <div class="kpi-val">¥{{ (liveStats.summary.gpu_cost || 0).toFixed(4) }}</div>
                <div class="kpi-note">路由器开销 ¥{{ (liveStats.summary.router_cost || 0).toFixed(5) }}</div>
              </div>
              <div class="kpi-card">
                <div class="kpi-lbl">质量门控失败升级</div>
                <div class="kpi-val">{{ liveStats.summary.escalated_cnt || 0 }} 次</div>
                <div class="kpi-note">自动保障高难度回答质量</div>
              </div>
            </div>

            <div class="live-grid">
              <div ref="livePieEl" class="pie-box" role="img" aria-label="在线模型调用占比饼图"></div>
              <div class="orch-list">
                <h3>编排模式分布</h3>
                <div v-for="o in liveStats.by_orchestration" :key="o.orchestration" class="orch-item">
                  <span><code>{{ o.orchestration }}</code></span>
                  <span>{{ o.calls }} 次 · 均耗 {{ (o.avg_time || 0).toFixed(2) }}s · ¥{{ o.token_cost.toFixed(4) }}</span>
                </div>
              </div>
            </div>

            <div tabindex="0" role="region" aria-labelledby="recent-log-cap" class="table-wrapper">
              <table class="data-tbl">
                <caption id="recent-log-cap" class="visually-hidden">最近 30 条在线路由与计费审计明细</caption>
                <thead>
                  <tr>
                    <th scope="col">时间</th>
                    <th scope="col">策略 / 编排</th>
                    <th scope="col">最终模型</th>
                    <th scope="col">难度/场景</th>
                    <th scope="col">升级</th>
                    <th scope="col">耗时(s)</th>
                    <th scope="col">Token费(¥)</th>
                    <th scope="col">GPU费(¥)</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="r in liveStats.recent" :key="r.id">
                    <th scope="row">{{ fmtTime(r.created_at) }}</th>
                    <td data-label="策略/编排">{{ r.strategy || 'manual' }} · {{ r.orchestration || 'direct_rag' }}</td>
                    <td data-label="最终模型"><code>{{ r.model_id }}</code></td>
                    <td data-label="难度/场景">{{ r.difficulty || '-' }} / {{ r.scenario || '-' }}</td>
                    <td data-label="升级">
                      <span v-if="r.escalated" class="pill pill-warn">⬆️ 升级</span>
                      <span v-else class="pill pill-ok">直达</span>
                    </td>
                    <td data-label="耗时">{{ (r.total_time || 0).toFixed(2) }}</td>
                    <td data-label="Token费">¥{{ (r.cost || 0).toFixed(5) }}</td>
                    <td data-label="GPU费">¥{{ (r.gpu_cost || 0).toFixed(5) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.routing-dialog {
  max-width: min(1060px, 95vw);
}
.sub-stat,
.sub-note {
  margin: 0.25rem 0 0;
  font-size: 0.8rem;
  color: var(--text-sub);
}
.head-btns {
  display: flex;
  align-items: center;
  gap: 0.45rem;
}
.empty-tip {
  padding: 2rem;
  text-align: center;
  color: var(--text-muted);
}

/* 遵循 modern-web-guidance tabs：单行滚动、aria-selected 非颜色边框指示、不改变尺寸 */
.rt-tablist {
  display: flex;
  overflow-x: auto;
  border-bottom: 1px solid var(--border);
  gap: 0.25rem;
  margin-bottom: 0.9rem;
  scroll-snap-type: inline proximity;
}
.rt-tab {
  position: relative;
  flex: none;
  border: 0;
  background: transparent;
  padding: 0.6rem 0.95rem;
  cursor: pointer;
  color: var(--text-sub);
  font-size: 0.86rem;
  white-space: nowrap;
  scroll-snap-align: start;
}
.rt-tab:hover {
  color: var(--text-main);
}
.rt-tab[aria-selected='true'] {
  color: var(--brand);
}
.rt-tab[aria-selected='true']::after {
  content: '';
  position: absolute;
  inset: auto 0 0;
  border-block-end: 3px solid var(--brand);
}

.panel-inner {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 0.7rem;
}
.kpi-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg-elevated);
  padding: 0.75rem 0.9rem;
}
.kpi-lbl {
  font-size: 0.76rem;
  color: var(--text-sub);
}
.kpi-val {
  font-size: 1.3rem;
  font-weight: 700;
  margin: 0.18rem 0;
  font-variant-numeric: tabular-nums;
}
.kpi-note {
  font-size: 0.73rem;
  color: var(--ok);
}

.chart-box {
  width: 100%;
  height: 300px;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.4rem;
}
.live-grid {
  display: grid;
  grid-template-columns: minmax(260px, 1fr) 1fr;
  gap: 0.85rem;
}
.pie-box {
  height: 240px;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.4rem;
}
.orch-list {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.85rem 1rem;
  background: var(--bg-elevated);
}
.orch-list h3 {
  margin: 0 0 0.6rem;
  font-size: 0.92rem;
}
.orch-item {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.45rem 0;
  border-bottom: 1px dashed var(--border);
  font-size: 0.82rem;
}

.arch-box {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.9rem 1.05rem;
  background: var(--bg-elevated);
}
.arch-box h2 {
  margin: 0 0 0.65rem;
  font-size: 0.96rem;
}
.dag-flow {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 0.65rem;
  list-style: none;
  margin: 0;
  padding: 0;
}
.dag-flow li {
  background: var(--bg-page);
  border: 1px solid var(--border);
  border-inline-start: 4px solid var(--brand);
  border-radius: 10px;
  padding: 0.65rem 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
  font-size: 0.8rem;
}
.dag-flow li span {
  color: var(--text-sub);
  line-height: 1.5;
}

/* 响应式表格：遵循 responsive-table 规范 */
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: 360px;
  container-type: inline-size;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-page);
}
.data-tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.8rem;
  font-variant-numeric: tabular-nums;
}
.data-tbl th,
.data-tbl td {
  padding: 0.48rem 0.65rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}
.data-tbl thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
}
.data-tbl thead th {
  background: var(--bg-elevated);
  font-weight: 600;
}
.data-tbl tbody th {
  position: sticky;
  inset-inline-start: 0;
  z-index: 1;
  background: var(--bg-page);
  font-weight: 600;
}
.row-hi th,
.row-hi td {
  background: var(--brand-soft);
}

@container (width < 560px) {
  .data-tbl,
  .data-tbl thead,
  .data-tbl tbody,
  .data-tbl tr,
  .data-tbl th,
  .data-tbl td {
    display: block;
    white-space: normal;
  }
  .data-tbl thead {
    display: none;
  }
  .data-tbl tr {
    margin: 0.5rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
  }
  .data-tbl tbody th {
    position: sticky;
    inset-block-start: 0;
    background: var(--bg-elevated);
  }
  .data-tbl td::before {
    content: attr(data-label) '：';
    font-weight: 600;
    color: var(--text-sub);
  }
}
</style>
