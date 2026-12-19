$ErrorActionPreference = "Continue"
$py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }
$fail = 0
function Step($title, $block) {
    Write-Host "== $title =="
    & $block
    if ($LASTEXITCODE -ne 0) { Write-Host "[STEP FAIL] $title"; $script:fail++ }
}
Step "1. 迁移检查" { & $py scripts\check_migrations.py }
Step "2. 应用迁移" { & $py scripts\migrate.py }
Step "3. 表结构检查" { & $py scripts\schema_check.py }
Step "4. doctor" { & $py scripts\doctor.py }
Step "5. 单元测试" { & $py -m pytest -q }
Step "6. 服务验收（需先 .\.venv\Scripts\python.exe -m app.main）" { & $py scripts\acceptance_matrix.py }
if ($fail -eq 0) { Write-Host "`nALL PASS" } else { Write-Host "`n$fail 个步骤失败"; exit 1 }
