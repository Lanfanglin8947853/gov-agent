<script setup lang="ts">
import { ref } from 'vue'
import { apiFetch, apiUrl, type BuiltinDatasetItem, type BuiltinSampleItem, type Stage3Presets } from '../api'
import { openModal } from '../utils/dialog'

const emit = defineEmits<{
  (e: 'launch-task', payload: { prompt: string; sampleId?: string; sampleTitle?: string; sampleUrl?: string }): void
}>()

const dialogRef = ref<HTMLDialogElement | null>(null)
const loading = ref(false)
const datasets = ref<BuiltinDatasetItem[]>([])
const samples = ref<BuiltinSampleItem[]>([])

const DATASET_PROMPTS: Record<string, string> = {
  tobacco_retail_gov:
    '请查询2026年度烟草专卖零售许可与市场监管月度统计表（tobacco_retail_gov），核算全年新办/延续许可证总数、中小学周边禁入驳回总数、查处违法案件总数及网办率变化趋势，并调用报表工具生成一份交互式政务研判专报。',
  hotline_12345:
    '请对2026年度12345政务便民热线工单统计表（hotline_12345）按诉求类别进行聚合分析，计算六大类诉求的总受理量、按期办结率与群众满意率，找出满意率最低的短板领域，并生成一份可视化督办研判专报。',
  admin_penalty_2026:
    '请分析2026年度各部门行政执法与行政处罚统计表（admin_penalty_2026），计算各部门“首违不罚”占处罚件数的比例及行政复议纠错率（撤销变更数/复议数），检索《行政处罚法》中关于首违不罚的条文依据，并生成监督研判专报。',
}

async function loadPresets() {
  loading.value = true
  try {
    const res = await apiFetch<Stage3Presets>('/api/stage3/presets')
    datasets.value = res.datasets || []
    samples.value = res.samples || []
  } catch {
  } finally {
    loading.value = false
  }
}

async function show() {
  openModal(dialogRef.value)
  if (!datasets.value.length && !samples.value.length) {
    await loadPresets()
  }
}

function runDatasetReport(ds: BuiltinDatasetItem) {
  const prompt =
    DATASET_PROMPTS[ds.table] ||
    `请分析内置政务统计表 ${ds.table}（${ds.title}）的核心指标分布，并生成一份可视化政务研判专报。`
  dialogRef.value?.close()
  emit('launch-task', { prompt })
}

function runSampleAudit(sm: BuiltinSampleItem) {
  dialogRef.value?.close()
  emit('launch-task', {
    prompt: sm.suggested_prompt,
    sampleId: sm.id,
    sampleTitle: sm.title,
    sampleUrl: sm.url,
  })
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="presets-dlg-title" class="presets-dialog">
    <header class="dialog-head">
      <div>
        <h1 id="presets-dlg-title">📂 政务统计数据集与多模态核验样例库（阶段三 M3）</h1>
        <p class="sub-note">
          支持一键触发“统计研判专报生成（含图表/网页/Excel/Word）”与“多模态材料看图初审 + 法规联动”，也可下载源 Excel 修改后重新上传分析。
        </p>
      </div>
      <form method="dialog">
        <button type="submit" class="btn btn-ghost" aria-label="关闭示例库窗口">✕</button>
      </form>
    </header>

    <div class="dialog-body">
      <div v-if="loading" class="empty-msg">正在加载内置政务数据与材料样例…</div>
      <template v-else>
        <section class="preset-sec" aria-labelledby="sec-ds-heading">
          <h2 id="sec-ds-heading">一、S3 政务数据分析与研判报表数据集（{{ datasets.length }} 套）</h2>
          <div class="ds-grid">
            <article v-for="ds in datasets" :key="ds.table" class="ds-card">
              <div class="ds-top">
                <span class="pill pill-ok">SQLite / Excel · {{ ds.rows }} 行</span>
                <code>{{ ds.table }}</code>
              </div>
              <h3>{{ ds.title }}</h3>
              <p class="ds-desc">{{ ds.description }}</p>
              <div class="col-chips">
                <span v-for="c in ds.columns" :key="c" class="col-tag">{{ c }}</span>
              </div>
              <div class="ds-actions">
                <button type="button" class="btn btn-primary" @click="runDatasetReport(ds)">
                  📊 一键生成研判专报
                </button>
                <a :href="apiUrl(ds.excel_url)" target="_blank" rel="noopener" download class="btn">📥 下载源 Excel</a>
              </div>
            </article>
          </div>
        </section>

        <section class="preset-sec" aria-labelledby="sec-sm-heading">
          <h2 id="sec-sm-heading">二、S4 多模态政务材料识别与合规审核样例（{{ samples.length }} 张）</h2>
          <div class="sm-grid">
            <article v-for="sm in samples" :key="sm.id" class="sm-card">
              <a :href="apiUrl(sm.url)" target="_blank" rel="noopener" class="sm-img-link">
                <img :src="apiUrl(sm.url)" :alt="sm.title" width="260" height="180" loading="lazy" />
              </a>
              <div class="sm-info">
                <h3>{{ sm.title }}</h3>
                <p class="ds-desc">{{ sm.desc }}</p>
                <button type="button" class="btn btn-primary" @click="runSampleAudit(sm)">
                  🔍 挂载材料并一键审核
                </button>
              </div>
            </article>
          </div>
        </section>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
.presets-dialog {
  max-width: min(960px, 95vw);
}
.sub-note {
  margin: 0.25rem 0 0;
  font-size: 0.8rem;
  color: var(--text-sub);
}
.empty-msg {
  padding: 2rem;
  text-align: center;
  color: var(--text-muted);
}
.preset-sec + .preset-sec {
  margin-top: 1.5rem;
}
.preset-sec h2 {
  margin: 0 0 0.75rem;
  font-size: 0.98rem;
}
.ds-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(275px, 1fr));
  gap: 0.85rem;
}
.ds-card,
.sm-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.9rem;
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.ds-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
  font-size: 0.78rem;
}
.ds-card h3,
.sm-card h3 {
  margin: 0.1rem 0;
  font-size: 0.95rem;
}
.ds-desc {
  margin: 0;
  font-size: 0.8rem;
  color: var(--text-sub);
  line-height: 1.5;
}
.col-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.28rem;
}
.col-tag {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.72rem;
  padding: 0.1rem 0.4rem;
  border-radius: 5px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  color: var(--text-sub);
}
.ds-actions {
  margin-top: auto;
  padding-top: 0.45rem;
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
}
.ds-actions a {
  text-decoration: none;
}
.sm-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(275px, 1fr));
  gap: 0.85rem;
}
.sm-img-link {
  display: block;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--border);
  background: var(--bg-page);
}
.sm-img-link img {
  display: block;
  width: 100%;
  height: 165px;
  object-fit: cover;
}
.sm-info {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  flex: 1;
}
.sm-info button {
  margin-top: auto;
}
</style>
