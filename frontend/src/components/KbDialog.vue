<script setup lang="ts">
import { ref } from 'vue'
import { apiFetch, type KbInfo, type SourceItem } from '../api'
import { openModal } from '../utils/dialog'

const props = defineProps<{ kbInfo: KbInfo }>()

const dialogRef = ref<HTMLDialogElement | null>(null)
const tab = ref<'debug' | 'laws'>('debug')

// 检索调试
const query = ref('行政处罚的追责期限是多久？')
const useVector = ref(true)
const useRerank = ref(true)
const topK = ref(6)
const searching = ref(false)
const searchRes = ref<{ mode: string; time: number; steps: string[]; hits: SourceItem[] } | null>(null)
const searchErr = ref('')

// 法规目录浏览
const lawFilter = ref('')
const laws = ref<Array<{ law: string; category: string; version_date: string; articles: number }>>([])
const loadingLaws = ref(false)

async function show() {
  openModal(dialogRef.value)
  if (!laws.value.length && props.kbInfo.ready) {
    await fetchLaws()
  }
}

async function runSearch() {
  if (!query.value.trim() || searching.value) return
  searching.value = true
  searchErr.value = ''
  try {
    searchRes.value = await apiFetch('/api/kb/search', {
      method: 'POST',
      body: JSON.stringify({
        query: query.value.trim(),
        k: topK.value,
        use_vector: useVector.value,
        use_rerank: useRerank.value,
      }),
    })
  } catch (err) {
    searchErr.value = err instanceof Error ? err.message : '检索失败'
  } finally {
    searching.value = false
  }
}

async function fetchLaws() {
  loadingLaws.value = true
  try {
    laws.value = await apiFetch(`/api/kb/laws?q=${encodeURIComponent(lawFilter.value.trim())}`)
  } finally {
    loadingLaws.value = false
  }
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="kb-dialog-title">
    <header class="dialog-head">
      <div>
        <h1 id="kb-dialog-title">📚 法律法规知识库与混合检索调试</h1>
        <p v-if="props.kbInfo.ready" class="sub-stat">
          已收录 <strong>{{ props.kbInfo.laws }}</strong> 部法律法规 · 共
          <strong>{{ props.kbInfo.articles }}</strong> 条条文 · 构建于 {{ props.kbInfo.built_at }}
        </p>
      </div>
      <form method="dialog">
        <button type="submit" class="btn btn-ghost" aria-label="关闭知识库窗口">✕</button>
      </form>
    </header>

    <div class="dialog-body">
      <div v-if="!props.kbInfo.ready" class="empty-tip">知识库正在构建或尚未加载，请稍后刷新。</div>
      <template v-else>
        <div class="tab-bar" role="tablist">
          <button
            type="button"
            role="tab"
            class="btn"
            :class="{ 'btn-primary': tab === 'debug' }"
            :aria-selected="tab === 'debug'"
            @click="tab = 'debug'"
          >
            🔍 混合检索调试台
          </button>
          <button
            type="button"
            role="tab"
            class="btn"
            :class="{ 'btn-primary': tab === 'laws' }"
            :aria-selected="tab === 'laws'"
            @click="tab = 'laws'; fetchLaws()"
          >
            📖 收录法规目录
          </button>
        </div>

        <section v-if="tab === 'debug'">
          <search>
            <form class="debug-form" @submit.prevent="runSearch">
              <div class="input-row">
                <label for="kb-debug-q" class="visually-hidden">输入检索测试问题</label>
                <input
                  id="kb-debug-q"
                  v-model="query"
                  name="q"
                  type="search"
                  placeholder="输入条号（如：《行政处罚法》第36条）或自然语言法律问题…"
                  required
                />
                <button type="submit" class="btn btn-primary" :disabled="searching">
                  {{ searching ? '检索中…' : '执行检索' }}
                </button>
              </div>
              <fieldset class="opt-fieldset">
                <legend class="visually-hidden">检索策略开关</legend>
                <span class="opt-item">
                  <input id="opt-vec" v-model="useVector" type="checkbox" name="use_vector" />
                  <label for="opt-vec">启用 bge-m3 向量召回</label>
                </span>
                <span class="opt-item">
                  <input id="opt-rerank" v-model="useRerank" type="checkbox" name="use_rerank" />
                  <label for="opt-rerank">启用 bge-reranker-v2-m3 重排序</label>
                </span>
              </fieldset>
            </form>
          </search>

          <div v-if="searchErr" class="err-line" role="status">{{ searchErr }}</div>

          <div v-if="searchRes" class="debug-result">
            <div class="trace-box">
              <span class="pill pill-ok">模式：{{ searchRes.mode }}</span>
              <span class="pill">耗时：{{ searchRes.time }}s</span>
              <span v-for="(st, i) in searchRes.steps" :key="i" class="pill">{{ st }}</span>
            </div>
            <div v-if="!searchRes.hits.length" class="empty-tip">未命中任何条文（若为虚构条号，将触发防幻觉拒答提示）。</div>
            <article v-for="(h, idx) in searchRes.hits" :key="idx" class="hit-card">
              <div class="hit-head">
                <strong>[{{ idx + 1 }}] 《{{ h.law }}》{{ h.article }}</strong>
                <span class="pill">得分 {{ h.score }}</span>
              </div>
              <div class="hit-meta">{{ h.chapter }} {{ h.section }} · 版本 {{ h.version_date }}</div>
              <pre class="hit-text">{{ h.text }}</pre>
            </article>
          </div>
        </section>

        <section v-else>
          <div class="cat-chips" v-if="props.kbInfo.categories">
            <span v-for="(cnt, cat) in props.kbInfo.categories" :key="cat" class="pill">
              {{ cat }}：{{ cnt }} 部
            </span>
          </div>
          <search>
            <form class="input-row" @submit.prevent="fetchLaws">
              <label for="kb-law-filter" class="visually-hidden">按法规名称筛选</label>
              <input
                id="kb-law-filter"
                v-model="lawFilter"
                name="law_q"
                type="search"
                autocorrect="off"
                spellcheck="false"
                placeholder="输入法律或行政法规名称筛选（如：行政处罚、劳动合同、政府信息公开）…"
              />
              <button type="submit" class="btn" :disabled="loadingLaws">查询</button>
            </form>
          </search>
          <div class="table-wrap">
            <table class="law-table">
              <thead>
                <tr>
                  <th>法规名称</th>
                  <th style="width: 120px">分类</th>
                  <th style="width: 115px">版本日期</th>
                  <th style="width: 80px">条数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="item in laws" :key="item.law + item.version_date">
                  <td class="truncate">{{ item.law }}</td>
                  <td>{{ item.category }}</td>
                  <td>{{ item.version_date }}</td>
                  <td>{{ item.articles }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
.sub-stat {
  margin: 0.2rem 0 0;
  font-size: 0.8rem;
  color: var(--text-muted);
}
.tab-bar {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
}
.debug-form {
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  margin-bottom: 1rem;
}
.input-row {
  display: flex;
  gap: 0.5rem;
}
.input-row input {
  flex: 1;
  padding: 0.55rem 0.8rem;
  border-radius: 10px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
}
.opt-fieldset {
  border: 0;
  padding: 0;
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 1rem;
  font-size: 0.85rem;
}
.opt-item {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}
.trace-box {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 0.85rem;
}
.hit-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.8rem 0.95rem;
  margin-bottom: 0.7rem;
  background: var(--bg-elevated);
}
.hit-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
}
.hit-meta {
  font-size: 0.78rem;
  color: var(--text-muted);
  margin: 0.2rem 0 0.45rem;
}
.hit-text {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
  font-size: 0.88rem;
  line-height: 1.6;
}
.cat-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  margin-bottom: 0.85rem;
}
.table-wrap {
  margin-top: 0.8rem;
  max-height: 46vh;
  overflow-y: auto;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.law-table {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  font-size: 0.86rem;
}
.law-table th,
.law-table td {
  padding: 0.5rem 0.7rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
.law-table th {
  background: var(--bg-elevated);
  position: sticky;
  top: 0;
}
.empty-tip {
  padding: 1.2rem;
  text-align: center;
  color: var(--text-muted);
}
.err-line {
  color: var(--err);
  margin-bottom: 0.7rem;
}
</style>
