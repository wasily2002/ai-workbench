# AI Workbench 桌面启动器
# 双击后像本地软件一样弹出独立窗口（应用模式，无地址栏）。
# 端口策略：不写死 8000（可能被其他项目占用），
#   1) 环境变量 WORKBENCH_API_PORT 优先；
#   2) 否则 8010..8040 依次探测：命中"自己"（health.ok + schema_versions）直接复用；
#   3) 都没命中则取第一个空闲端口启动服务。
# 参数用 $args 解析：Windows PowerShell 5.1 读取无 BOM 的 UTF-8 中文脚本时
# 会把 param 块吃坏，导致 -Probe 绑定为空。
$Probe = ($args -contains '-Probe') -or ($args -contains '--probe')

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }

$Ports = @()
if ($env:WORKBENCH_API_PORT) { $Ports += [int]$env:WORKBENCH_API_PORT }
$Ports += 8010..8040 | Where-Object { $Ports -notcontains $_ }

$PortFile = Join-Path $env:LOCALAPPDATA "AIWorkbench\port.txt"
if (Test-Path $PortFile) {
    $saved = Get-Content $PortFile -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($saved -match '^\d+$' -and $Ports -notcontains [int]$saved) { $Ports = @([int]$saved) + $Ports }
}

function Test-Workbench([int]$Port) {
    # 只有同时具备 health.ok 与 schema_versions 的响应才算本服务
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
        return ($r.ok -eq $true -and $null -ne $r.schema_versions)
    } catch { return $false }
}

function Test-Free([int]$Port) {
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect("127.0.0.1", $Port)
        $c.Close()
        return $false
    } catch { return $true }
}

$Port = $null
foreach ($p in $Ports) { if (Test-Workbench $p) { $Port = $p; $started = $false; break } }

if (-not $Port) {
    foreach ($p in $Ports) { if (Test-Free $p) { $Port = $p; break } }
    if (-not $Port) { Write-Error "8010-8040 全部被占用，请手工设置 WORKBENCH_API_PORT"; exit 1 }
    $started = $true
}

$AppUrl = "http://127.0.0.1:$Port/static/app.html"
Write-Host "AI Workbench -> $AppUrl"

if ($Probe) {
    $ok = Test-Workbench $Port
    Write-Output ("port={0} started={1} ok={2}" -f $Port, $started, $ok)
    return
}

if ($started) {
    New-Item -ItemType Directory -Force -Path (Split-Path $PortFile) | Out-Null
    & $Python "scripts\migrate.py" *> "$env:TEMP\wb_migrate.log"
    $env:WORKBENCH_API_PORT = "$Port"
    Start-Process -FilePath $Python `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port" `
        -WorkingDirectory $Root -WindowStyle Hidden
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Workbench $Port) { break }
    }
    if (-not (Test-Workbench $Port)) {
        Write-Error "服务未在 $Port 启动，日志见 $env:TEMP\wb_migrate.log，或手工运行 .venv\Scripts\python.exe -m uvicorn app.main:app --port $Port"
        exit 1
    }
}
Set-Content -Path $PortFile -Value $Port -Encoding ascii

# 找一个支持 --app 的 Chromium 内核浏览器
$pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
$candidates = New-Object System.Collections.Generic.List[string]
foreach ($root in @($env:ProgramFiles, $pf86, $env:LOCALAPPDATA)) {
    if (-not $root) { continue }
    $candidates.Add((Join-Path $root 'Google\Chrome\Application\chrome.exe'))
    $candidates.Add((Join-Path $root 'Microsoft\Edge\Application\msedge.exe'))
}
$browser = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
$ProfileDir = Join-Path $env:LOCALAPPDATA "AIWorkbench\browser"

if ($browser) {
    New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
    Start-Process -FilePath $browser -ArgumentList @(
        "--app=$AppUrl",
        "--user-data-dir=$ProfileDir",
        "--window-size=1440,960",
        "--no-first-run",
        "--no-default-browser-check"
    )
} else {
    Start-Process $AppUrl
}
