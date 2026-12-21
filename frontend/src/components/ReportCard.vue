<script setup lang="ts">
import * as echarts from 'echarts'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { apiUrl, type GovReportItem } from '../api'

const props = defineProps<{
  report: GovReportItem
}>()

const chartEl = ref<HTMLElement | null>(null)
let chartInst: echarts.ECharts | null = null
let resizeObs: ResizeObserver | null = null

const tableCols = computed(() => props.report.table?.columns || [])
const tableRows = computed(() => props.report.table?.rows || [])

function buildThemedOption(raw: Record<string, unknown>) {
  const opt = JSON.parse(JSON.stringify(raw || {}))
  const css = getComputedStyle(document.documentElement)
  const textMain = css.getPropertyValue('--text-main').trim() || '#111827'
  const textSub = css.getPropertyValue('--text-sub').trim() || '#4b5563'
  const borderCol = css.getPropertyValue('--border').trim() || '#e5e7eb'

  opt.backgroundColor = 'transparent'
  opt.textStyle = { ...(opt.textStyle || {}), color: textMain }
  if (opt.title && typeof opt.title === 'object') {
    opt.title.textStyle = { ...(opt.title.textStyle || {}), color: textMain }
  }
  if (opt.legend && typeof opt.legend === 'object') {
    opt.legend.textStyle = { ...(opt.legend.textStyle || {}), color: textSub }
  }
  if (opt.xAxis) {
    const xs = Array.isArray(opt.xAxis) ? opt.xAxis : [opt.xAxis]
    for (const ax of xs) {
      ax.axisLabel = { ...(ax.axisLabel || {}), color: textSub }
      ax.axisLine = { lineStyle: { color: borderCol } }
    }
  }
  if (opt.yAxis) {
    const ys = Array.isArray(opt.yAxis) ? opt.yAxis : [opt.yAxis]
    for (const ay of ys) {
      ay.axisLabel = { ...(ay.axisLabel || {}), color: textSub }
      ay.splitLine = { ...(ay.splitLine || {}), lineStyle: { type: 'dashed', color: borderCol } }
    }
  }
  return opt
}

function renderChart() {
  if (!chartEl.value) return
  if (!chartInst) {
    chartInst = echarts.init(chartEl.value)
  }
  chartInst.setOption(buildThemedOption(props.report.echarts_option), true)
}

onMounted(async () => {
  await nextTick()
  renderChart()
  if (chartEl.value && typeof ResizeObserver !== 'undefined') {
    resizeObs = new ResizeObserver(() => {
      chartInst?.resize()
    })
    resizeObs.observe(chartEl.value)
  }
})

watch(
  () => props.report,
  () => {
    renderChart()
  },
  { deep: true },
)

onBeforeUnmount(() => {
  resizeObs?.disconnect()
  chartInst?.dispose()
  chartInst = null
})
</script>

<template>
  <section class="gov-report-card" :aria-labelledby="`rep-title-${report.id}`">
    <header class="rep-head">
      <div class="rep-meta-top">
        <span class="rep-badge">政务数据智能研判专报</span>
        <div class="rep-links">
          <a :href="apiUrl(report.view_url)" target="_blank" rel="noopener" class="btn btn-primary rep-link-btn">
            🖥️ 打开独立专报页
          </a>
          <a :href="apiUrl(report.excel_url)" target="_blank" rel="noopener" download class="btn rep-link-btn">
            📥 下载 Excel
          </a>
          <a :href="apiUrl(report.word_url)" target="_blank" rel="noopener" download class="btn rep-link-btn">
            📄 下载 Word
          </a>
        </div>
      </div>
      <h3 :id="`rep-title-${report.id}`" class="rep-title">{{ report.title }}</h3>
      <div class="rep-sub">{{ report.subtitle }} · 生成时间 {{ report.created_at }}</div>
    </header>

    <div v-if="report.kpis?.length" class="rep-kpis">
      <div v-for="(k, idx) in report.kpis" :key="idx" class="rep-kpi-item">
        <div class="kpi-lbl">{{ k.label }}</div>
        <div class="kpi-val">{{ k.value }}</div>
        <div v-if="k.note" class="kpi-note">{{ k.note }}</div>
      </div>
    </div>

    <div
      ref="chartEl"
      class="rep-chart"
      role="img"
      :aria-label="`${report.title} 交互式统计图表`"
    ></div>

    <details v-if="tableCols.length && tableRows.length" class="rep-tbl-details">
      <summary>查看报表汇总数据明细表（{{ tableRows.length }} 行 × {{ tableCols.length }} 列）</summary>
      <div
        tabindex="0"
        role="region"
        :aria-labelledby="`rep-tbl-cap-${report.id}`"
        class="table-wrapper"
      >
        <table class="rep-table">
          <caption :id="`rep-tbl-cap-${report.id}`" class="visually-hidden">
            {{ report.title }} 统计数据汇总表
          </caption>
          <thead>
            <tr>
              <th v-for="(col, ci) in tableCols" :key="ci" scope="col">{{ col }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, ri) in tableRows" :key="ri">
              <template v-for="(cell, ci) in row" :key="ci">
                <th v-if="ci === 0" scope="row">{{ cell }}</th>
                <td v-else :data-label="tableCols[ci] || ''">{{ cell }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
    </details>
  </section>
</template>

<style scoped>
.gov-report-card {
  margin: 0.75rem 0;
  border: 1px solid var(--border-strong);
  border-top: 4px solid #b91c1c;
  border-radius: 14px;
  background: var(--bg-page);
  padding: 1rem 1.15rem;
  box-shadow: 0 4px 18px rgba(0, 0, 0, 0.06);
}

.rep-head {
  border-bottom: 1px solid var(--border);
  padding-bottom: 0.7rem;
  margin-bottom: 0.85rem;
}

.rep-meta-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 0.45rem;
}

.rep-badge {
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #b91c1c;
  background: rgba(185, 28, 28, 0.08);
  padding: 0.18rem 0.55rem;
  border-radius: 6px;
}

.rep-links {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}

.rep-link-btn {
  text-decoration: none;
  padding: 0.28rem 0.65rem;
  font-size: 0.78rem;
}

.rep-title {
  margin: 0.2rem 0;
  font-size: 1.08rem;
  line-height: 1.35;
}

.rep-sub {
  font-size: 0.78rem;
  color: var(--text-muted);
}

.rep-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 0.6rem;
  margin-bottom: 0.85rem;
}

.rep-kpi-item {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
  padding: 0.6rem 0.75rem;
}

.kpi-lbl {
  font-size: 0.75rem;
  color: var(--text-sub);
}

.kpi-val {
  font-size: 1.18rem;
  font-weight: 700;
  margin: 0.15rem 0;
  font-variant-numeric: tabular-nums;
}

.kpi-note {
  font-size: 0.72rem;
  color: var(--ok);
}

.rep-chart {
  width: 100%;
  height: 310px;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 0.4rem;
}

/* 折叠明细表：遵循 accordion 与 responsive-table 规范 */
.rep-tbl-details {
  margin-top: 0.75rem;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg-elevated);
  font-size: 0.82rem;
}

.rep-tbl-details > summary {
  list-style: none;
  display: flex;
  align-items: center;
  gap: 0.5ch;
  padding: 0.5rem 0.75rem;
  cursor: pointer;
  font-weight: 500;
  color: var(--text-sub);
}

.rep-tbl-details > summary::-webkit-details-marker {
  display: none;
}

.rep-tbl-details > summary::before {
  content: "";
  inline-size: 0.9em;
  block-size: 0.9em;
  flex-shrink: 0;
  background-color: currentColor;
  mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath fill='black' d='M3.2 5.3a.75.75 0 0 1 1.06-.05L8 8.63l3.74-3.38a.75.75 0 1 1 1.01 1.11l-4.25 3.84a.75.75 0 0 1-1 0L3.25 6.36a.75.75 0 0 1-.05-1.06Z'/%3E%3C/svg%3E") no-repeat center / contain;
  rotate: -90deg;
}

.rep-tbl-details[open] > summary::before {
  rotate: 0deg;
}

.rep-tbl-details::details-content {
  interpolate-size: allow-keywords;
  overflow: clip;
  contain: layout;
}

.rep-tbl-details:not([open])::details-content {
  block-size: 0;
}

@media (prefers-reduced-motion: no-preference) {
  .rep-tbl-details > summary::before {
    transition: rotate 0.2s;
  }
  .rep-tbl-details::details-content {
    transition: block-size, content-visibility, display;
    transition-duration: 0.25s;
    transition-timing-function: ease-in-out;
    transition-behavior: allow-discrete;
  }
}

.table-wrapper {
  overflow: auto;
  max-inline-size: 100%;
  max-block-size: 320px;
  container-type: inline-size;
  border-top: 1px solid var(--border);
  background: var(--bg-page);
  border-radius: 0 0 10px 10px;
}

.rep-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.8rem;
  font-variant-numeric: tabular-nums;
}

.rep-table th,
.rep-table td {
  padding: 0.45rem 0.65rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}

.rep-table thead {
  position: sticky;
  inset-block-start: 0;
  z-index: 2;
}

.rep-table thead th {
  background: var(--bg-elevated);
  font-weight: 600;
}

.rep-table tbody th {
  position: sticky;
  inset-inline-start: 0;
  z-index: 1;
  background: var(--bg-page);
  font-weight: 600;
}

@container (width < 520px) {
  .rep-table,
  .rep-table thead,
  .rep-table tbody,
  .rep-table tr,
  .rep-table th,
  .rep-table td {
    display: block;
    white-space: normal;
  }
  .rep-table thead {
    display: none;
  }
  .rep-table tr {
    margin: 0.5rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
  }
  .rep-table tbody th {
    position: sticky;
    inset-block-start: 0;
    background: var(--bg-elevated);
  }
  .rep-table td::before {
    content: attr(data-label) "：";
    font-weight: 600;
    color: var(--text-sub);
  }
}
</style>
