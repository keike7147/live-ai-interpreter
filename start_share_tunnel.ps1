$ErrorActionPreference = "Stop"
$tunnelBin = Join-Path $PSScriptRoot "tools\cloudflared.exe"
if (-not (Test-Path $tunnelBin)) {
    Write-Error "未找到 $tunnelBin，请先下载 cloudflared-windows-amd64.exe。"
}
Write-Host "正在生成临时 HTTPS 远程试用链接（关闭本窗口即可立即收回试用权限）..." -ForegroundColor Cyan
& $tunnelBin tunnel --url http://127.0.0.1:8000 --protocol http2
