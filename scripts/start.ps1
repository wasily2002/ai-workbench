$ErrorActionPreference="Continue"
if (Test-Path .venv\Scripts\Activate.ps1) { . .venv\Scripts\Activate.ps1 }
Start-Process -NoNewWindow -FilePath "python" -ArgumentList "-m","app.main"
Start-Sleep 2
Write-Host "http://127.0.0.1:8000/static/app.html"
