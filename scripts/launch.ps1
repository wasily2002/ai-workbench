# AI Workbench 桌面启动器
# 目标：双击后像本地软件一样弹出独立窗口（应用模式，无地址栏），而不是普通浏览器标签页。
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }
$AppUrl = "http://127.0.0.1:8000/static/app.html"
$Health = "http://127.0.0.1:8000/api/health"
# 独立 profile：任务栏/窗口与日常浏览器互不干扰，也让窗口有自己的图标与登录态
$LocalAppData = $env:LOCALAPPDATA
if (-not $LocalAppData) { $LocalAppData = Join-Path $env:USERPROFILE 'AppData\Local' }
$ProfileDir = Join-Path $LocalAppData "AIWorkbench\browser"

function Test-Up {
    try {
        $r = Invoke-WebRequest -Uri $Health -UseBasicParsing -TimeoutSec 2
        return $r.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-Up)) {
    & $Python "scripts\migrate.py" *> "$env:TEMP\wb_migrate.log"
    Start-Process -FilePath $Python -ArgumentList "-m", "app.main" -WorkingDirectory $Root -WindowStyle Hidden
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Up) { break }
    }
}

# 找一个支持 --app 的 Chromium 内核浏览器
$pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
$candidates = New-Object System.Collections.Generic.List[string]
foreach ($root in @($env:ProgramFiles, $pf86, $env:LOCALAPPDATA)) {
    if (-not $root) { continue }
    $candidates.Add((Join-Path $root 'Microsoft\Edge\Application\msedge.exe'))
    $candidates.Add((Join-Path $root 'Google\Chrome\Application\chrome.exe'))
}
$browser = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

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
    # 没有 Chromium 内核时退回默认浏览器
    Start-Process $AppUrl
}
