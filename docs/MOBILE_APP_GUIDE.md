# 政务智能助手（GovAgent）iOS 与 Android 手机端安装、演示与打包指南

> **适用环境**：无本地 Mac 电脑的 Windows 开发环境 + 实验室服务器 `192.168.69.236:8090`（实验室内网 Wi-Fi 或校园网 VPN）
> **Android 安装包位置**：`mobile_dist/gov-agent-android.apk`（同时挂载于服务器 `http://192.168.69.236:8090/api/mobile/android.apk`）
> **iOS 免签桌面客户端入口**：`http://192.168.69.236:8090/api/mobile/ios.mobileconfig` 及 Safari 主屏幕独立全屏应用（另附 `frontend/ios/` Xcode 原生工程与 GitHub Actions 云端 `.ipa` 流水线）

---

## 一、双端总体落地方案说明（如何在没有 Mac 的情况下同时交付安卓与 iPhone 端）

针对“手头无 Mac 电脑、拥有安卓手机与 iPhone、需安装到导师与课题组手机现场演示（不上架商店）、演示时连接实验室 Wi-Fi 或学校 VPN”的实际条件，本项目构建了**一套 Vue 3 + Capacitor 代码底座驱动的双端完整交付方案**：

| 终端平台 | 交付形态 | 安装方式与有效期限 | 核心体验（均直连 `192.168.69.236:8090` 大模型集群） |
|---|---|---|---|
| **Android 端** | **原生正式签名安装包**（`gov-agent-android.apk`，包名 `com.govagent.app`） | 手机连实验室 Wi-Fi/VPN 后在网页点按钮直接下载安装，或微信/数据线传包安装；**永久有效** | 独立桌面图标、沉浸式全屏原生壳、登录页动态配置/检测服务器 IP、调起后置相机拍照审证照、交互式 ECharts 专报、唤起系统下载 Excel/Word |
| **iOS 端（推荐现场演示）** | **iOS 全屏独立桌面客户端**（Apple 官方 WebClip 配置描述文件 `.mobileconfig` + 独立 PWA） | iPhone 连实验室 Wi-Fi/VPN 后用 Safari 打开服务器地址，一键安装描述文件或“添加到主屏幕”；**无需 Mac、无需 \$99 证书、无 7 天过期闪退限制** | 桌面生成独立“政务智能助手”蓝金图标、隐藏 Safari 地址栏与底栏、刘海/灵动岛安全区适配、调起 iPhone 相机直拍自动 EXIF 正向矫正、完整 ECharts 与专报预览 |
| **iOS 端（原生 IPA 备选）** | **Capacitor iOS Xcode 工程**（`frontend/ios/`）+ **GitHub Actions 云端 macOS 构建**（`.github/workflows/build-ios-android.yml`） | 推送代码至 GitHub 自动由云端 macOS Runner 编译出 `GovAgent-unsigned.ipa`，在 Windows 上用 **Sideloadly** 输入个人 Apple ID 刷入自己 iPhone | 原生 `WKWebView` `.ipa` 包（注：免费 Apple ID 签名受苹果系统限制每 7 天需重签且仅限本人手机，因此**给导师自己的 iPhone 安装时强烈推荐上面的免签全屏桌面客户端**） |

---

## 二、向导师现场演示手机端的完整步骤

### 第一步：启动服务器大模型与 Web 服务
在电脑 PowerShell 执行一键启动（若服务已在线可跳过）：
```powershell
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\service.ps1 start
```

### 第二步：在 Android 手机上安装与演示
1. 将你的安卓手机（或导师的安卓手机）连入**实验室同一局域网 Wi-Fi**（或开启学校 VPN）；
2. 打开手机**自带系统浏览器**（Chrome / 华为浏览器 / 小米浏览器，建议不要在微信内置窗口点 APK，以免微信拦截 `.apk` 后缀），输入：
   ```text
   http://192.168.69.236:8090
   ```
3. 在登录页底部点击 **「📱 下载安装 iOS / Android 手机客户端」** → 点击 **「📥 下载 Android 安装包（.apk）」**（或直接在浏览器输入 `http://192.168.69.236:8090/api/mobile/android.apk`）；
4. 下载完成后点击安装（国产手机若提示“未在应用市场备案的应用”，选择“继续安装 / 了解风险并安装”——该包已使用独立 Release 证书正式签名，非 Debug 调试包）；
5. 打开桌面上的 **「政务智能助手」** App：
   - 展开登录页 **「🌐 服务器地址配置」**，默认已填好 `http://192.168.69.236:8090`，可当着导师的面点一下 **「🔌 测试服务器连通」**（显示 `✅ 连接成功`）；
   - 输入 `admin` / `admin123` 登录；
   - 点击输入框左下角 **「📷 拍照审表」**，现场对着纸质材料或电脑屏幕上的《营业执照》拍一张照片发送，演示 `Qwen3-VL-4B` 看图核验 + 法规溯源；
   - 点击左上角 `⇥` 呼出抽屉菜单，打开 **「📂 政务数据与材料示例」** 一键生成烟草专卖或 12345 专报，演示手机端交互图表与点击下载 Excel/Word。

### 第三步：在 iPhone（你或导师的 iPhone）上安装与演示
1. 将 iPhone 连入**实验室 Wi-Fi**（或开启学校 VPN）；
2. 打开 iPhone 自带的 **Safari 浏览器**，访问：
   ```text
   http://192.168.69.236:8090
   ```
3. **任选以下两种方式之一（均只需 10 秒，永不过期）**：
   - **最快方式（Safari 添加到主屏幕）**：点击 Safari 底部中间的**“分享”图标** → 向下滑动点击 **「添加到主屏幕」** → 右上角点击 **「添加」**；
   - **配置描述文件方式**：点击登录页底部 **「📱 下载安装 iOS / Android 手机客户端」** → 点击 **「📲 安装 iOS 桌面客户端描述文件」** → Safari 弹窗点“允许” → 打开 iPhone **「设置」** 顶部出现的 **「已下载描述文件」** → 点击右上角 **「安装」**；
4. 返回 iPhone 主屏幕，点击新生成的蓝金配色 **「政务智能助手」** 图标：
   - 应用将以**无浏览器地址栏的独立全屏模式**启动，顶部灵动岛/刘海与底部横条均已做安全区留白适配；
   - 登录后同样支持 **「📷 拍照审表」**（后端已自动处理 iPhone 竖拍照片的 EXIF 旋转与大图压缩）、流式对话、ECharts 专报渲染以及一键切换 `📊 评测看板` / `🔀 路由看板`。

---

## 三、后续修改代码后如何重新打包手机端

以后如果你修改了 `frontend/src/` 下的任何前端界面代码，只需在本地 PowerShell 运行一条命令：

```powershell
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\build_mobile.ps1
```

该脚本会自动依次完成：
1. `vue-tsc` 类型检查与 `vite build` 前端编译；
2. `npx cap copy android` 与 `npx cap copy ios` 同步双端原生工程资源；
3. 调用本地 JDK 21 与 Android SDK 重新打出正式签名 `mobile_dist\gov-agent-android.apk`；
4. 通过 `deploy.py` 增量上传新前端与新 `.apk` 到服务器（若服务器 `web` 服务正在运行，补一句 `.\service.ps1 restart web` 即刻生效）。

---

## 四、附：如何在无 Mac 电脑时通过云端编译原生 iOS `.ipa` 并用 Windows 刷机

如果导师额外想看原生 `.ipa` 安装包构建流程，本项目已准备好全套工程：
1. 将项目代码推送到你的 GitHub 私有仓库；
2. 在 GitHub 仓库页面打开 **Actions → Build iOS (.ipa) & Android (.apk) Clients → Run workflow**；
3. GitHub 云端 `macos-latest` 虚拟机将自动调用 Xcode 编译 `frontend/ios/App/App.xcodeproj` 并产出 `GovAgent-unsigned.ipa` 构建产物；
4. 下载 `GovAgent-unsigned.ipa` 到你的 Windows 电脑，安装免费工具 **Sideloadly**（需同时安装 Windows 版 iTunes 驱动），用数据线连接你的 iPhone，拖入 `.ipa` 并输入你自己的普通 Apple ID，Sideloadly 会在 Windows 上自动申请苹果免费个人签名并将原生 `.ipa` 安装进 iPhone。
