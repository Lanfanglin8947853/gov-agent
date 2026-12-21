<script setup lang="ts">
import { computed, ref } from 'vue'
import { apiFetch } from '../api'
import { openModal } from '../utils/dialog'

const emit = defineEmits<{ (e: 'try-question', q: string): void }>()

interface SetMetrics {
  n?: number
  accuracy?: number
  hallucination_rate?: number
  fabricated?: number
  content_mismatch?: number
  abstained?: number
  recall?: number | null
  mrr?: number | null
  avg_latency_s?: number | null
  avg_ttft_s?: number | null
  avg_tps?: number | null
  cost_per_1k_cny?: number
  cost_per_1k_correct_cny?: number
}

interface ConcurrencyRow {
  concurrency: number
  requests: number
  avg_ttft_s: number
  p95_ttft_s: number
  avg_latency_s: number
  p95_latency_s: number
  system_tokens_per_s: number
}

interface CaseItem {
  category: string
  qid: string
  question: string
  bad_config: string
  bad_answer: string
  good_config: string
  good_answer: string
  root_cause: string
  fix: string
}

interface EvalSummaryResp {
  ready: boolean
  generated_at?: string
  datasets?: { S1: number; S2: number; S3: number; total: number }
  ablation_32b?: Record<string, { label: string; S1: SetMetrics; S2: SetMetrics; S3: SetMetrics; ALL: SetMetrics }>
  model_compare?: Array<{
    model: string
    config: string
    label: string
    S1: SetMetrics
    S2: SetMetrics
    S3: SetMetrics
    ALL: SetMetrics
  }>
  concurrency?: { tested_at?: string; models?: Record<string, ConcurrencyRow[]> }
  cases?: CaseItem[]
}

type TabKey = 'ablation' | 'models' | 'cases'
type SplitKey = 'ALL' | 'S1' | 'S2' | 'S3'

const dialogRef = ref<HTMLDialogElement | null>(null)
const loading = ref(false)
const data = ref<EvalSummaryResp>({ ready: false })
const activeTab = ref<TabKey>('ablation')
const split = ref<SplitKey>('ALL')

const CFG_ORDER = ['C1', 'C2', 'C3', 'C4', 'C5', 'C6'] as const

const ablationRows = computed(() => {
  const ab = data.value.ablation_32b
  if (!ab) return []
  return CFG_ORDER.filter((k) => ab[k]).map((k) => ({
    code: k,
    label: ab[k].label,
    m: ab[k][split.value] || {},
  }))
})

function selectTab(key: TabKey, ev?: Event) {
  activeTab.value = key
  const el = ev?.currentTarget as HTMLElement | null
  el?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

async function fetchSummary() {
  loading.value = true
  try {
    data.value = await apiFetch<EvalSummaryResp>('/api/eval/summary')
  } catch {
    data.value = { ready: false }
  } finally {
    loading.value = false
  }
}

async function show() {
  openModal(dialogRef.value)
  await fetchSummary()
}

function tryInChat(q: string) {
  dialogRef.value?.close()
  emit('try-question', q)
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="eval-dialog-title" class="eval-dialog">
    <header class="dialog-head">
      <div>
        <h1 id="eval-dialog-title">📊 阶段二评测、检索消融与幻觉归因看板</h1>
        <p v-if="data.ready && data.datasets" class="sub-stat">
          标准化题库 <strong>{{ data.datasets.total }}</strong> 题（S1 条文直查 {{ data.datasets.S1 }} · S2 政务办事场景
          {{ data.datasets.S2 }} · S3 幻觉诱导 {{ data.datasets.S3 }}） · 更新于 {{ data.generated_at }}
        </p>
      </div>
      <div class="head-btns">
        <button type="button" class="btn" :disabled="loading" @click="fetchSummary">
          {{ loading ? '刷新中…' : '刷新数据' }}
        </button>
        <form method="dialog">
          <button type="submit" class="btn btn-ghost" aria-label="关闭评测看板">✕</button>
        </form>
      </div>
    </header>

    <div class="dialog-body">
      <div v-if="loading && !data.ready" class="empty-tip">正在读取阶段二评测数据…</div>
      <div v-else-if="!data.ready" class="empty-tip">
        阶段二汇总实验正在后台运行或尚未生成（完成后点击右上角“刷新数据”即可展示）。
      </div>

      <template v-else>
        <!-- 单行滚动标签栏：遵循 focusgroup="tablist nomemory" 与非颜色下划线指示 -->
        <div class="eval-tablist" role="tablist" v-bind="{ focusgroup: 'tablist nomemory' }" aria-label="阶段二评测分析视图">
          <button
            id="eval-tab-ablation"
            type="button"
            role="tab"
            class="eval-tab"
            :aria-selected="activeTab === 'ablation' ? 'true' : 'false'"
            v-bind="activeTab === 'ablation' ? { focusgroupstart: '' } : {}"
            @click="selectTab('ablation', $event)"
            @focus="selectTab('ablation', $event)"
          >
            🔬 六组检索与防幻觉消融（C1–C6）
          </button>
          <button
            id="eval-tab-models"
            type="button"
            role="tab"
            class="eval-tab"
            :aria-selected="activeTab === 'models' ? 'true' : 'false'"
            v-bind="activeTab === 'models' ? { focusgroupstart: '' } : {}"
            @click="selectTab('models', $event)"
            @focus="selectTab('models', $event)"
          >
            ⚖️ 大小模型成本对比（4B vs 32B）与并发压测
          </button>
          <button
            id="eval-tab-cases"
            type="button"
            role="tab"
            class="eval-tab"
            :aria-selected="activeTab === 'cases' ? 'true' : 'false'"
            v-bind="activeTab === 'cases' ? { focusgroupstart: '' } : {}"
            @click="selectTab('cases', $event)"
            @focus="selectTab('cases', $event)"
          >
            🩺 典型幻觉与失败归因案例（{{ data.cases?.length || 0 }}）
          </button>
        </div>

        <!-- 面板 1：六组消融对比 -->
        <div
          role="tabpanel"
          aria-labelledby="eval-tab-ablation"
          :tabindex="activeTab === 'ablation' ? 0 : undefined"
          v-bind="activeTab === 'ablation' ? {} : { hidden: 'until-found' }"
          @beforematch="selectTab('ablation')"
        >
          <div class="panel-inner">
            <fieldset class="split-fieldset">
              <legend class="visually-hidden">选择评测子集</legend>
              <span v-for="sk in (['ALL', 'S1', 'S2', 'S3'] as SplitKey[])" :key="sk" class="split-opt">
                <input :id="`split-${sk}`" v-model="split" type="radio" name="eval-split" :value="sk" />
                <label :for="`split-${sk}`">
                  {{
                    sk === 'ALL'
                      ? `全部题集 (${data.datasets?.total})`
                      : sk === 'S1'
                        ? `S1 条文直查 (${data.datasets?.S1})`
                        : sk === 'S2'
                          ? `S2 政务办事场景 (${data.datasets?.S2})`
                          : `S3 幻觉诱导 (${data.datasets?.S3})`
                  }}
                </label>
              </span>
            </fieldset>

            <!-- 直观准确率 vs 幻觉率条形对比 -->
            <div class="bar-chart" aria-label="各配置准确率与幻觉率对比图">
              <div v-for="row in ablationRows" :key="row.code" class="bar-row">
                <div class="bar-label truncate">{{ row.label }}</div>
                <div class="bar-tracks">
                  <div class="track-line">
                    <span class="track-tag">准确率</span>
                    <div class="track-bg">
                      <div class="track-fill fill-ok" :style="{ width: `${row.m.accuracy ?? 0}%` }"></div>
                    </div>
                    <strong class="track-val">{{ row.m.accuracy ?? 0 }}%</strong>
                  </div>
                  <div class="track-line">
                    <span class="track-tag">幻觉率</span>
                    <div class="track-bg">
                      <div class="track-fill fill-err" :style="{ width: `${row.m.hallucination_rate ?? 0}%` }"></div>
                    </div>
                    <strong class="track-val">{{ row.m.hallucination_rate ?? 0 }}%</strong>
                  </div>
                </div>
              </div>
            </div>

            <!-- 语义化响应式数据表 -->
            <div tabindex="0" role="region" aria-labelledby="ablation-table-cap" class="table-wrapper">
              <table class="resp-table ablation-table">
                <caption id="ablation-table-cap">
                  Qwen3-32B-AWQ 六组检索与核验配置消融指标表（当前视图：{{ split }}）
                </caption>
                <thead>
                  <tr>
                    <th scope="col">配置方案</th>
                    <th scope="col">题数</th>
                    <th scope="col">准确率</th>
                    <th scope="col">幻觉率</th>
                    <th scope="col">编造条号</th>
                    <th scope="col">Recall@6</th>
                    <th scope="col">MRR</th>
                    <th scope="col">平均耗时</th>
                    <th scope="col">首字 TTFT</th>
                    <th scope="col">千次成本</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in ablationRows" :key="row.code">
                    <th scope="row">{{ row.label }}</th>
                    <td>{{ row.m.n ?? '—' }}</td>
                    <td><strong>{{ row.m.accuracy ?? '—' }}%</strong></td>
                    <td>{{ row.m.hallucination_rate ?? '—' }}%</td>
                    <td>{{ row.m.fabricated ?? 0 }}</td>
                    <td>{{ row.m.recall != null ? row.m.recall.toFixed(3) : '—' }}</td>
                    <td>{{ row.m.mrr != null ? row.m.mrr.toFixed(3) : '—' }}</td>
                    <td>{{ row.m.avg_latency_s != null ? `${row.m.avg_latency_s}s` : '—' }}</td>
                    <td>{{ row.m.avg_ttft_s != null ? `${row.m.avg_ttft_s}s` : '—' }}</td>
                    <td>¥{{ row.m.cost_per_1k_cny ?? '—' }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- 面板 2：4B vs 32B 对比 + 并发压测 -->
        <div
          role="tabpanel"
          aria-labelledby="eval-tab-models"
          :tabindex="activeTab === 'models' ? 0 : undefined"
          v-bind="activeTab === 'models' ? {} : { hidden: 'until-found' }"
          @beforematch="selectTab('models')"
        >
          <div class="panel-inner">
            <div tabindex="0" role="region" aria-labelledby="model-cmp-cap" class="table-wrapper">
              <table class="resp-table model-table">
                <caption id="model-cmp-cap">
                  轻量模型（Qwen3-VL-4B）与主力模型（Qwen3-32B-AWQ）准确率及成本对比
                </caption>
                <thead>
                  <tr>
                    <th scope="col">模型与配置</th>
                    <th scope="col">全集准确率</th>
                    <th scope="col">S1 直查</th>
                    <th scope="col">S2 场景</th>
                    <th scope="col">S3 防幻觉</th>
                    <th scope="col">全集幻觉率</th>
                    <th scope="col">平均耗时</th>
                    <th scope="col">千次调用成本</th>
                    <th scope="col">千次正确成本</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="mc in data.model_compare || []" :key="mc.model + mc.config">
                    <th scope="row">{{ mc.label }}</th>
                    <td><strong>{{ mc.ALL?.accuracy ?? '—' }}%</strong></td>
                    <td>{{ mc.S1?.accuracy ?? '—' }}%</td>
                    <td>{{ mc.S2?.accuracy ?? '—' }}%</td>
                    <td>{{ mc.S3?.accuracy ?? '—' }}%</td>
                    <td>{{ mc.ALL?.hallucination_rate ?? '—' }}%</td>
                    <td>{{ mc.ALL?.avg_latency_s ?? '—' }}s</td>
                    <td>¥{{ mc.ALL?.cost_per_1k_cny ?? '—' }}</td>
                    <td><strong>¥{{ mc.ALL?.cost_per_1k_correct_cny ?? '—' }}</strong></td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div tabindex="0" role="region" aria-labelledby="conc-table-cap" class="table-wrapper" style="margin-top: 1.25rem">
              <table class="resp-table conc-table">
                <caption id="conc-table-cap">
                  不同并发度（1 / 2 / 4 / 8）下的首字延迟（TTFT）与系统总吞吐压测
                </caption>
                <thead>
                  <tr>
                    <th scope="col">模型</th>
                    <th scope="col">并发度</th>
                    <th scope="col">平均 TTFT</th>
                    <th scope="col">P95 TTFT</th>
                    <th scope="col">平均总延迟</th>
                    <th scope="col">P95 总延迟</th>
                    <th scope="col">系统总吞吐</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="(levels, mid) in data.concurrency?.models || {}" :key="mid">
                    <tr v-for="lv in levels" :key="`${mid}-${lv.concurrency}`">
                      <th scope="row"><code>{{ mid }}</code>（并发 {{ lv.concurrency }}）</th>
                      <td>{{ lv.concurrency }}</td>
                      <td>{{ lv.avg_ttft_s }}s</td>
                      <td>{{ lv.p95_ttft_s }}s</td>
                      <td>{{ lv.avg_latency_s }}s</td>
                      <td>{{ lv.p95_latency_s }}s</td>
                      <td><strong>{{ lv.system_tokens_per_s }} tok/s</strong></td>
                    </tr>
                  </template>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- 面板 3：典型幻觉与失败归因案例 -->
        <div
          role="tabpanel"
          aria-labelledby="eval-tab-cases"
          :tabindex="activeTab === 'cases' ? 0 : undefined"
          v-bind="activeTab === 'cases' ? {} : { hidden: 'until-found' }"
          @beforematch="selectTab('cases')"
        >
          <div class="panel-inner">
            <article v-for="c in data.cases || []" :key="c.qid + c.category" class="case-card">
              <div class="case-top">
                <div>
                  <span class="pill">{{ c.qid }}</span>
                  <strong class="case-cat">{{ c.category }}</strong>
                </div>
                <button type="button" class="btn" @click="tryInChat(c.question)">在对话中实测此题 →</button>
              </div>
              <p class="case-q"><strong>测试问题：</strong>{{ c.question }}</p>
              <div class="cmp-grid">
                <div class="cmp-box cmp-bad">
                  <div class="cmp-title">❌ {{ c.bad_config }}</div>
                  <div class="cmp-text">{{ c.bad_answer }}</div>
                </div>
                <div class="cmp-box cmp-good">
                  <div class="cmp-title">✅ {{ c.good_config }}</div>
                  <div class="cmp-text">{{ c.good_answer }}</div>
                </div>
              </div>
              <div class="case-foot">
                <div><strong>🔍 原因剖析：</strong>{{ c.root_cause }}</div>
                <div><strong>🛠️ 解决措施：</strong>{{ c.fix }}</div>
              </div>
            </article>
          </div>
        </div>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
.eval-dialog {
  max-width: min(1040px, 95vw);
}
.sub-stat {
  margin: 0.2rem 0 0;
  font-size: 0.8rem;
  color: var(--text-muted);
}
.head-btns {
  display: flex;
  align-items: center;
  gap: 0.45rem;
}
.empty-tip {
  padding: 2rem 1rem;
  text-align: center;
  color: var(--text-muted);
}

/* 单行滚动标签栏：不折行、不改变选中态尺寸、伪元素边框画下划线 */
.eval-tablist {
  display: flex;
  overflow-x: auto;
  border-block-end: 1px solid var(--border);
  gap: 0.25rem;
}
.eval-tab {
  position: relative;
  flex: none;
  border: 0;
  background: transparent;
  padding: 0.65rem 0.95rem;
  font-size: 0.88rem;
  font-weight: 500;
  color: var(--text-sub);
  cursor: pointer;
  white-space: nowrap;
}
.eval-tab:hover {
  color: var(--text-main);
  background: var(--bg-hover);
}
.eval-tab[aria-selected='true'] {
  color: var(--brand);
}
.eval-tab[aria-selected='true']::after {
  content: '';
  position: absolute;
  inset: auto 0 0;
  border-block-end: 3px solid var(--brand);
}

/* 面板间距统一放在内部子容器，避免 hidden="until-found" 渲染空白条 */
.panel-inner {
  padding-block-start: 1rem;
}

.split-fieldset {
  border: 0;
  padding: 0;
  margin: 0 0 0.9rem;
  display: flex;
  flex-wrap: wrap;
  gap: 0.9rem;
  font-size: 0.85rem;
}
.split-opt {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}

/* 条形对比图 */
.bar-chart {
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  padding: 0.85rem 1rem;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg-elevated);
  margin-block-end: 1rem;
}
.bar-row {
  display: grid;
  grid-template-columns: minmax(170px, 240px) 1fr;
  align-items: center;
  gap: 0.8rem;
}
.bar-label {
  font-size: 0.82rem;
  font-weight: 600;
}
.bar-tracks {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.track-line {
  display: grid;
  grid-template-columns: 44px 1fr 48px;
  align-items: center;
  gap: 0.45rem;
  font-size: 0.75rem;
}
.track-tag {
  color: var(--text-muted);
}
.track-bg {
  height: 8px;
  border-radius: 999px;
  background: var(--bg-hover);
  overflow: hidden;
}
.track-fill {
  height: 100%;
  border-radius: 999px;
}
.fill-ok {
  background: var(--ok);
}
.fill-err {
  background: var(--err);
}
.track-val {
  text-align: right;
}

/* 语义化响应式表格：支持粘性行列头与窄容器卡片化折叠 */
.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: min(420px, 60vh);
  container-type: inline-size;
  border: 1px solid var(--border);
  border-radius: 12px;
}
.resp-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.83rem;
}
.resp-table caption {
  text-align: left;
  padding: 0.6rem 0.85rem;
  font-weight: 600;
  background: var(--bg-elevated);
  border-block-end: 1px solid var(--border);
}
.resp-table th,
.resp-table td {
  padding: 0.5rem 0.7rem;
  border-block-end: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}
.resp-table thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
}
.resp-table thead th {
  background: var(--bg-elevated);
  font-weight: 600;
}
.resp-table tbody th {
  position: sticky;
  inset-inline-start: 0;
  z-index: 1;
  background: var(--bg-page);
  font-weight: 600;
}

.ablation-table {
  --label-2: '题数';
  --label-3: '准确率';
  --label-4: '幻觉率';
  --label-5: '编造条号';
  --label-6: 'Recall@6';
  --label-7: 'MRR';
  --label-8: '平均耗时';
  --label-9: '首字TTFT';
  --label-10: '千次成本';
}
.model-table {
  --label-2: '全集准确率';
  --label-3: 'S1直查';
  --label-4: 'S2场景';
  --label-5: 'S3防幻觉';
  --label-6: '全集幻觉率';
  --label-7: '平均耗时';
  --label-8: '千次调用成本';
  --label-9: '千次正确成本';
}
.conc-table {
  --label-2: '并发度';
  --label-3: '平均TTFT';
  --label-4: 'P95 TTFT';
  --label-5: '平均总延迟';
  --label-6: 'P95总延迟';
  --label-7: '系统总吞吐';
}

@container (width < 600px) {
  .resp-table,
  .resp-table thead,
  .resp-table tbody,
  .resp-table tr,
  .resp-table th,
  .resp-table td {
    display: block;
    white-space: normal;
  }
  .resp-table thead {
    display: none;
  }
  .resp-table tr {
    margin: 0.65rem;
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
  }
  .resp-table tbody th {
    position: sticky;
    inset-block-start: 0;
    background: var(--bg-elevated);
  }
  .resp-table td:nth-child(2)::before { content: var(--label-2) '：'; font-weight: 600; }
  .resp-table td:nth-child(3)::before { content: var(--label-3) '：'; font-weight: 600; }
  .resp-table td:nth-child(4)::before { content: var(--label-4) '：'; font-weight: 600; }
  .resp-table td:nth-child(5)::before { content: var(--label-5) '：'; font-weight: 600; }
  .resp-table td:nth-child(6)::before { content: var(--label-6) '：'; font-weight: 600; }
  .resp-table td:nth-child(7)::before { content: var(--label-7) '：'; font-weight: 600; }
  .resp-table td:nth-child(8)::before { content: var(--label-8) '：'; font-weight: 600; }
  .resp-table td:nth-child(9)::before { content: var(--label-9) '：'; font-weight: 600; }
  .resp-table td:nth-child(10)::before { content: var(--label-10) '：'; font-weight: 600; }
}

/* 归因案例卡片 */
.case-card {
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 0.95rem 1.05rem;
  margin-block-end: 0.9rem;
  background: var(--bg-page);
}
.case-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.5rem;
}
.case-cat {
  margin-inline-start: 0.5rem;
  font-size: 0.92rem;
}
.case-q {
  margin: 0.6rem 0;
  font-size: 0.88rem;
}
.cmp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 0.7rem;
  margin-block-end: 0.65rem;
}
.cmp-box {
  border-radius: 10px;
  padding: 0.65rem 0.8rem;
  font-size: 0.82rem;
}
.cmp-bad {
  background: var(--err-bg);
  border: 1px solid var(--border);
}
.cmp-good {
  background: var(--ok-bg);
  border: 1px solid var(--border);
}
.cmp-title {
  font-weight: 600;
  margin-block-end: 0.3rem;
}
.cmp-text {
  white-space: pre-wrap;
  line-height: 1.55;
}
.case-foot {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-size: 0.81rem;
  color: var(--text-sub);
}
</style>
