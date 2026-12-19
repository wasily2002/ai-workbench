$token = -join ((1..32) | ForEach-Object { [char]((65..90)+(97..122)+(48..57) | Get-Random) })
Set-Content -Path "web\config.js" -Value "window.WORKBENCH_CONFIG={api_token:'$token',api_base:''};" -Encoding UTF8
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.InterfaceAlias -notlike "*Loopback*" } | Select-Object -First 1).IPAddress
Write-Host "LAN: http://${ip}:8000/static/app.html?token=$token"
$env:WORKBENCH_API_TOKEN = $token
Start-Process -NoNewWindow -FilePath "python" -ArgumentList "-m","app.main"
