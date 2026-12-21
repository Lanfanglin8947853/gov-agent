<script setup lang="ts">
import { ref } from 'vue'
import { apiFetch, type ModelItem } from '../api'
import { openModal } from '../utils/dialog'

const props = defineProps<{ models: ModelItem[]; isAdmin: boolean }>()
const emit = defineEmits<{ (e: 'refresh-models'): void; (e: 'reload-kb'): void }>()

interface StatRow {
  model_id: string
  n: number
  ttft: number | null
  t: number | null
  pt: number | null
  ct: number | null
  cost: number | null
  errors: number
}

interface UserRow {
  id: string
  username: string
  role: string
  created_at: number
}

const dialogRef = ref<HTMLDialogElement | null>(null)
const stats = ref<StatRow[]>([])
const users = ref<UserRow[]>([])
const newUsername = ref('')
const newPassword = ref('')
const newRole = ref<'user' | 'admin'>('user')
const msg = ref('')

async function loadData() {
  emit('refresh-models')
  if (!props.isAdmin) return
  try {
    const [s, u] = await Promise.all([
      apiFetch<StatRow[]>('/api/admin/stats'),
      apiFetch<UserRow[]>('/api/admin/users'),
    ])
    stats.value = s
    users.value = u
  } catch {}
}

async function show() {
  msg.value = ''
  openModal(dialogRef.value)
  await loadData()
}

async function createAccount() {
  msg.value = ''
  try {
    await apiFetch('/api/admin/users', {
      method: 'POST',
      body: JSON.stringify({
        username: newUsername.value.trim(),
        password: newPassword.value,
        role: newRole.value,
      }),
    })
    newUsername.value = ''
    newPassword.value = ''
    msg.value = '✅ 已创建新账号'
    await loadData()
  } catch (err) {
    msg.value = err instanceof Error ? `❌ ${err.message}` : '❌ 创建失败'
  }
}

async function reloadKb() {
  msg.value = ''
  try {
    await apiFetch('/api/admin/kb/reload', { method: 'POST' })
    emit('reload-kb')
    msg.value = '✅ 已重新加载知识库索引'
  } catch (err) {
    msg.value = err instanceof Error ? `❌ ${err.message}` : '❌ 重载失败'
  }
}

defineExpose({ show })
</script>

<template>
  <dialog ref="dialogRef" v-bind="{ closedby: 'any' }" aria-labelledby="admin-dialog-title">
    <header class="dialog-head">
      <h1 id="admin-dialog-title">🛠️ 模型状态、计费统计与系统管理</h1>
      <form method="dialog">
        <button type="submit" class="btn btn-ghost" aria-label="关闭管理窗口">✕</button>
      </form>
    </header>
    <div class="dialog-body">
      <div class="sec-head">
        <h2>已注册模型与实时在线状态</h2>
        <div class="actions">
          <button type="button" class="btn" @click="loadData">刷新状态</button>
          <button v-if="props.isAdmin" type="button" class="btn" @click="reloadKb">重载知识库</button>
        </div>
      </div>

      <div class="model-grid">
        <div v-for="m in props.models" :key="m.id" class="model-card">
          <div class="mc-top">
            <strong>{{ m.name }}</strong>
            <span class="pill" :class="m.online ? 'pill-ok' : 'pill-warn'">
              {{ m.online ? '● 在线' : '○ 离线' }}
            </span>
          </div>
          <div class="mc-role">{{ m.role }}</div>
          <div class="mc-tags">
            <span v-if="m.vision" class="pill">👁️ 视觉多模态</span>
            <span v-if="m.thinking" class="pill">🧠 深度思考</span>
            <span class="pill">计价 ¥{{ m.price_in }}/{{ m.price_out }} /百万tok</span>
          </div>
        </div>
      </div>

      <template v-if="props.isAdmin">
        <h2>调用性能与模拟计费统计</h2>
        <div class="table-box">
          <table>
            <thead>
              <tr>
                <th>模型 ID</th>
                <th>调用次数</th>
                <th>平均首字延迟</th>
                <th>平均总耗时</th>
                <th>输入/输出 Tokens</th>
                <th>折算总成本</th>
                <th>错误数</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!stats.length">
                <td colspan="7" style="text-align: center; color: var(--text-muted)">暂无对话调用记录</td>
              </tr>
              <tr v-for="s in stats" :key="s.model_id">
                <td><code>{{ s.model_id }}</code></td>
                <td>{{ s.n }}</td>
                <td>{{ s.ttft != null ? `${s.ttft.toFixed(3)}s` : '—' }}</td>
                <td>{{ s.t != null ? `${s.t.toFixed(2)}s` : '—' }}</td>
                <td>{{ s.pt ?? 0 }} / {{ s.ct ?? 0 }}</td>
                <td>¥{{ (s.cost ?? 0).toFixed(5) }}</td>
                <td>{{ s.errors }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <h2>内网访问账号管理（关闭公开注册）</h2>
        <form class="user-form" @submit.prevent="createAccount">
          <div class="uf-field">
            <label for="new-user-name">新账号名</label>
            <input
              id="new-user-name"
              v-model="newUsername"
              name="new_username"
              type="text"
              minlength="2"
              maxlength="32"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
              required
            />
          </div>
          <div class="uf-field">
            <label for="new-user-pw">初始密码（至少6位）</label>
            <input
              id="new-user-pw"
              v-model="newPassword"
              name="new_password"
              type="password"
              autocomplete="new-password"
              minlength="6"
              required
            />
          </div>
          <div class="uf-field">
            <label for="new-user-role">角色</label>
            <select id="new-user-role" v-model="newRole" name="role">
              <option value="user">普通测试用户</option>
              <option value="admin">管理员</option>
            </select>
          </div>
          <button type="submit" class="btn btn-primary">创建账号</button>
        </form>
        <p v-if="msg" role="status" class="status-msg">{{ msg }}</p>

        <div class="user-chips">
          <span v-for="u in users" :key="u.id" class="pill">
            👤 {{ u.username }}（{{ u.role }}）
          </span>
        </div>
      </template>
    </div>
  </dialog>
</template>

<style scoped>
h2 {
  font-size: 0.96rem;
  margin: 1.2rem 0 0.65rem;
}
.sec-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
}
.sec-head h2 {
  margin-top: 0;
}
.actions {
  display: flex;
  gap: 0.45rem;
}
.model-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 0.7rem;
}
.model-card {
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 0.8rem 0.95rem;
  background: var(--bg-elevated);
}
.mc-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 0.4rem;
}
.mc-role {
  font-size: 0.8rem;
  color: var(--text-muted);
  margin: 0.25rem 0 0.5rem;
}
.mc-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
}
.table-box {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 10px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.84rem;
}
th,
td {
  padding: 0.5rem 0.65rem;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
th {
  background: var(--bg-elevated);
}
.user-form {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 0.6rem;
}
.uf-field {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
}
.uf-field label {
  font-size: 0.78rem;
  color: var(--text-sub);
}
.uf-field input,
.uf-field select {
  padding: 0.45rem 0.65rem;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--bg-page);
}
.status-msg {
  font-size: 0.85rem;
  margin: 0.5rem 0;
}
.user-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-top: 0.65rem;
}
</style>
