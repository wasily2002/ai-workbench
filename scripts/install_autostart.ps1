$workdir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$script = Join-Path $workdir "scripts\start.ps1"
$lnk = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\AIWorkbench.lnk"
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = "powershell.exe"; $s.Arguments = "-WindowStyle Hidden -File `"$script`""
$s.WorkingDirectory = $workdir; $s.Save()
Write-Host "Installed: $lnk"
