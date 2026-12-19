Get-Process python,pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
Write-Host "Stopped."
