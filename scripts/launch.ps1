# AI Workbench 桌面启动器：已在跑就只开浏览器，否则先迁移再拉起服务
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }
$Url = "http://127.0.0.1:8000/hud/"
$Health = "http://127.0.0.1:8000/api/health"

function Test-Up {
    try {
        $r = Invoke-WebRequest -Uri $Health -UseBasicParsing -TimeoutSec 2
        return $r.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-Up)) {
    # 迁移幂等，失败不阻塞启动
    & $Python "scripts\migrate.py" *> "$env:TEMP\wb_migrate.log"
    Start-Process -FilePath $Python -ArgumentList "-m", "app.main" -WorkingDirectory $Root -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        if (Test-Up) { break }
    }
}

Start-Process $Url
