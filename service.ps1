<#
.SYNOPSIS
  在 Windows 本地一键控制远程服务器上的 GovAgent 服务（自动同步最新脚本并执行）。
.EXAMPLE
  .\service.ps1 status
  .\service.ps1 start
  .\service.ps1 stop
  .\service.ps1 restart web
#>
param(
  [ValidateSet("start", "stop", "restart", "status")]
  [string]$Action = "status",
  [string]$Target = "all"
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"
Set-Location $PSScriptRoot
python deploy.py --run "bash service.sh $Action $Target"
