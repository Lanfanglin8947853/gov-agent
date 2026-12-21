<#
.SYNOPSIS
  政务智能助手（GovAgent）移动端一键构建与同步脚本（Windows）
  1. 编译 Vue 3 前端静态资源 -> backend/static
  2. 同步 Capacitor Android / iOS Web 资源
  3. 调用本地 JDK 21 + Android SDK 编译正式签名安装包 -> mobile_dist/gov-agent-android.apk
  4. 增量上传至实验室服务器（若 Web 端在线则自动平滑重启 web 服务）
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

$env:JAVA_HOME = "C:\Users\AAA\.jdks\jbr-21.0.11"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"

Write-Host "==> [1/4] 类型检查并构建前端静态资源..." -ForegroundColor Cyan
Push-Location "$Root\frontend"
npx.cmd vue-tsc --noEmit
npm.cmd run build

Write-Host "==> [2/4] 同步资源至 Capacitor Android 与 iOS 原生工程..." -ForegroundColor Cyan
npx.cmd cap copy android
npx.cmd cap copy ios
Pop-Location

Write-Host "==> [3/4] 编译正式签名 Android 安装包 (.apk)..." -ForegroundColor Cyan
Push-Location "$Root\frontend\android"
.\gradlew.bat assembleRelease --no-daemon
Pop-Location

New-Item -ItemType Directory -Force "$Root\mobile_dist" | Out-Null
$ApkSrc = "$Root\frontend\android\app\build\outputs\apk\release\app-release.apk"
$ApkDst = "$Root\mobile_dist\gov-agent-android.apk"
Copy-Item $ApkSrc $ApkDst -Force
$SizeMB = [math]::Round((Get-Item $ApkDst).Length / 1MB, 2)
Write-Host "    已生成签名 APK: $ApkDst ($SizeMB MB)" -ForegroundColor Green

Write-Host "==> [4/4] 同步移动端安装包与前后端至服务器..." -ForegroundColor Cyan
python "$Root\deploy.py"
Write-Host "==> 全部完成！启动服务后访问 http://192.168.69.236:8090 即可在网页弹窗中一键下载安装双端客户端。" -ForegroundColor Green
