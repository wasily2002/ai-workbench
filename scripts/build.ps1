$ErrorActionPreference = "Stop"
Write-Host "构建可分发目录 dist\ (保留源码结构，供 run_packaged.ps1 使用)"
if (Test-Path dist) { Remove-Item -Recurse -Force dist }
New-Item -ItemType Directory -Force dist | Out-Null
Copy-Item app, web, chrome-ext, scripts, deploy -Destination dist -Recurse
Copy-Item requirements*.txt, .env.example, README.md -Destination dist
Write-Host "完成: dist\"
