import { ref } from 'vue'

export type ColorSchemePref = 'system' | 'light' | 'dark'

export const schemePref = ref<ColorSchemePref>('system')
export const systemIsDark = ref(false)

function applyMeta(pref: ColorSchemePref) {
  const meta = document.querySelector('meta[name="color-scheme"]') as HTMLMetaElement | null
  if (meta) {
    meta.content = pref === 'system' ? 'light dark' : pref
  }
}

export function initTheme() {
  if (typeof window === 'undefined') return
  try {
    const saved = localStorage.getItem('color-scheme')
    schemePref.value = saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    schemePref.value = 'system'
  }
  applyMeta(schemePref.value)

  const mql = window.matchMedia('(prefers-color-scheme: dark)')
  systemIsDark.value = mql.matches
  mql.addEventListener('change', (e) => {
    // 仅同步系统当前状态用于设置界面提示，绝不删除已存储的用户覆盖项
    systemIsDark.value = e.matches
  })

  window.addEventListener('storage', (e) => {
    if (e.key === 'color-scheme') {
      const v = e.newValue
      schemePref.value = v === 'light' || v === 'dark' ? v : 'system'
      applyMeta(schemePref.value)
    }
  })
}

export function setThemePref(pref: ColorSchemePref) {
  schemePref.value = pref
  applyMeta(pref)
  try {
    if (pref === 'system') {
      localStorage.removeItem('color-scheme')
    } else {
      localStorage.setItem('color-scheme', pref)
    }
  } catch {}
}
