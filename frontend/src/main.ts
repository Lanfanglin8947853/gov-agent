import { createApp } from 'vue'
import App from './App.vue'
import './style.css'
import { vSafeHtml } from './utils/sanitize'
import { initTheme } from './utils/theme'

if (typeof HTMLElement !== 'undefined' && !Object.hasOwn(HTMLElement.prototype, 'focusGroup')) {
  void import('@microsoft/focusgroup-polyfill').then(({ polyfill }) => polyfill())
}

initTheme()

const app = createApp(App)
app.directive('safe-html', vSafeHtml)
app.mount('#app')
