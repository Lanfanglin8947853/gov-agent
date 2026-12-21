import MarkdownIt from 'markdown-it'
import type { Directive } from 'vue'

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
})

const ALLOWED_ELEMENTS = [
  'p', 'br', 'b', 'i', 'strong', 'em', 'del', 's',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'ul', 'ol', 'li', 'blockquote', 'hr',
  'pre', 'code', 'span', 'a', 'button',
  'table', 'thead', 'tbody', 'tr', 'th', 'td',
]

const ALLOWED_ATTRIBUTES = ['class', 'href', 'target', 'rel', 'type', 'value', 'colspan', 'rowspan']

let domPurifyPromise: Promise<{ sanitize: (s: string, cfg: Record<string, unknown>) => string }> | undefined

function loadDOMPurify() {
  domPurifyPromise ??= import('dompurify').then((m) => (m.default ?? m) as never)
  return domPurifyPromise
}

export async function safeSetHTML(el: HTMLElement, html: string): Promise<void> {
  const proto = Element.prototype as Element & {
    setHTML?: (input: string, options?: { sanitizer?: { elements: string[]; attributes: string[] } }) => void
  }
  if ('setHTML' in proto && typeof proto.setHTML === 'function') {
    proto.setHTML.call(el, html, {
      sanitizer: { elements: ALLOWED_ELEMENTS, attributes: ALLOWED_ATTRIBUTES },
    })
  } else {
    const DOMPurify = await loadDOMPurify()
    el.innerHTML = DOMPurify.sanitize(html, {
      ALLOWED_TAGS: [...ALLOWED_ELEMENTS, '#text'],
      ALLOWED_ATTR: ALLOWED_ATTRIBUTES,
      ALLOW_ARIA_ATTR: false,
      ALLOW_DATA_ATTR: false,
      KEEP_CONTENT: false,
    })
  }
}

/**
 * 将 Markdown 渲染为 HTML，并把代码区域外的 [1]、[2] 引用标号替换为可点击按钮。
 */
export function renderMarkdownWithCitations(raw: string, maxCite: number): string {
  let html = md.render(raw || '')
  if (maxCite <= 0) return html
  // 仅在 <pre>/<code> 之外替换 [n]
  const parts = html.split(/(<pre[\s\S]*?<\/pre>|<code[\s\S]*?<\/code>)/gi)
  html = parts
    .map((seg, idx) => {
      if (idx % 2 === 1) return seg
      return seg.replace(/\[(\d{1,2})\]/g, (full, numStr) => {
        const n = Number(numStr)
        if (n >= 1 && n <= maxCite) {
          return `<button type="button" class="cite-badge" value="${n}">[${n}]</button>`
        }
        return full
      })
    })
    .join('')
  return html
}

interface SafeHtmlBinding {
  text: string
  maxCite?: number
}

const seqMap = new WeakMap<HTMLElement, number>()

async function applySafe(el: HTMLElement, val: SafeHtmlBinding | string) {
  const text = typeof val === 'string' ? val : val?.text ?? ''
  const maxCite = typeof val === 'string' ? 0 : val?.maxCite ?? 0
  const nextSeq = (seqMap.get(el) ?? 0) + 1
  seqMap.set(el, nextSeq)
  const html = renderMarkdownWithCitations(text, maxCite)
  // 若原生 setHTML 可用则同步完成，避免流式输出闪烁
  const proto = Element.prototype as Element & {
    setHTML?: (input: string, options?: { sanitizer?: { elements: string[]; attributes: string[] } }) => void
  }
  if ('setHTML' in proto && typeof proto.setHTML === 'function') {
    proto.setHTML.call(el, html, {
      sanitizer: { elements: ALLOWED_ELEMENTS, attributes: ALLOWED_ATTRIBUTES },
    })
    return
  }
  const DOMPurify = await loadDOMPurify()
  if (seqMap.get(el) !== nextSeq) return
  el.innerHTML = DOMPurify.sanitize(html, {
    ALLOWED_TAGS: [...ALLOWED_ELEMENTS, '#text'],
    ALLOWED_ATTR: ALLOWED_ATTRIBUTES,
    ALLOW_ARIA_ATTR: false,
    ALLOW_DATA_ATTR: false,
    KEEP_CONTENT: false,
  })
}

export const vSafeHtml: Directive<HTMLElement, SafeHtmlBinding | string> = {
  mounted(el, binding) {
    void applySafe(el, binding.value)
  },
  updated(el, binding) {
    if (
      typeof binding.value === 'object' &&
      typeof binding.oldValue === 'object' &&
      binding.value?.text === binding.oldValue?.text &&
      binding.value?.maxCite === binding.oldValue?.maxCite
    ) {
      return
    }
    void applySafe(el, binding.value)
  },
}
