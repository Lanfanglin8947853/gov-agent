/**
 * 原生 <dialog closedby="any"> 辅助函数：包含不支持 closedby 的浏览器点击遮罩关闭回退。
 */
const wired = new WeakSet<HTMLDialogElement>()

export function ensureLightDismissFallback(dialog: HTMLDialogElement | null) {
  if (!dialog || wired.has(dialog)) return
  wired.add(dialog)
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    let pressedOutside = false
    const isOutside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect()
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
    }
    dialog.addEventListener('pointerdown', (e) => {
      pressedOutside = e.target === dialog && isOutside(e)
    })
    dialog.addEventListener('pointerup', (e) => {
      if (pressedOutside && e.target === dialog && isOutside(e)) {
        dialog.close()
      }
      pressedOutside = false
    })
  }
}

export function openModal(dialog: HTMLDialogElement | null) {
  if (!dialog) return
  ensureLightDismissFallback(dialog)
  if (!dialog.open) {
    dialog.showModal()
  }
}
