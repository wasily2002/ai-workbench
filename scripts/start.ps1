# 轻量启动脚本（开发用）：起服务并打印地址。
# 端口不写死 8000——可能被其他项目占用。优先 WORKBENCH_API_PORT，否则取第一个空闲的 8010..8040。
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (Test-Path .venv\Scripts\Activate.ps1) { . .venv\Scripts\Activate.ps1 }

$Port = $null
$preferred = @()
if ($env:WORKBENCH_API_PORT) { $preferred += [int]$env:WORKBENCH_API_PORT }
$preferred += 8010..8040

foreach ($p in $preferred) {
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect("127.0.0.1", $p); $c.Close()
    } catch { $Port = $p; break }
}
if (-not $Port) { Write-Error "8010-8040 全部被占用，请设置 WORKBENCH_API_PORT"; exit 1 }

$env:WORKBENCH_API_PORT = "$Port"
Start-Process -NoNewWindow -FilePath "python" -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port"
Start-Sleep 2
Write-Host "http://127.0.0.1:$Port/static/app.html"
