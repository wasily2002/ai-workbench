$ErrorActionPreference = "Continue"
Set-Location dist
if (Test-Path ..\.venv\Scripts\Activate.ps1) { . ..\.venv\Scripts\Activate.ps1 }
python -c "from app.db import apply_migrations; print(apply_migrations())"
python -m app.main
