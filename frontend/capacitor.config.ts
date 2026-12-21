import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'com.govagent.app',
  appName: '政务智能助手',
  webDir: '../backend/static',
  server: {
    // 使用 http scheme 以允许向实验室内网 http://192.168.69.236:8090 发起流式请求，避免 Mixed Content 拦截
    androidScheme: 'http',
    iosScheme: 'capacitor',
    cleartext: true,
  },
}

export default config
