# 开发用启动脚本：--reload 让 app/*.py 改完即生效，hud/*.html 由静态挂载天然生效。
# 页面侧还有 /api/hud/version 轮询（R159 热更新），改完 HTML 不用手动刷新。
#   powershell -File scripts\serve_dev.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:TEMP = 'D:\wbshots'; $env:TMP = 'D:\wbshots'
New-Item -ItemType Directory -Force -Path D:\wbshots | Out-Null
& "$root\.venv\Scripts\python.exe" -m uvicorn app.main:app --port 8010 --reload `
    --reload-dir app *> D:\wbshots\srv.log
