param([int]$Port = 9940, [string]$Path = "/hud/universe3d.html?drive=1")
$ErrorActionPreference = "Stop"
$chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"
$prof = "D:\cdp-prof-" + [guid]::NewGuid().ToString("N").Substring(0,6)
$p = Start-Process -FilePath $chrome -ArgumentList @(
  "--headless=new", "--hide-scrollbars", "--enable-unsafe-swiftshader",
  "--use-gl=angle", "--use-angle=swiftshader",
  "--window-size=1440,900", "--remote-debugging-port=$Port", "--user-data-dir=$prof",
  "--no-first-run", "--no-default-browser-check", "--remote-allow-origins=*",
  "about:blank"
) -PassThru -WindowStyle Hidden
$page = $null
for ($t = 0; $t -lt 20; $t++) { Start-Sleep -Seconds 2; try { $page = (Invoke-RestMethod "http://127.0.0.1:$Port/json/list" -TimeoutSec 3) | Where-Object { $_.type -eq "page" } | Select-Object -First 1 } catch {}; if ($page) { break } }
if (-not $page) { "chrome not ready"; exit 1 }
$ws = New-Object System.Net.WebSockets.ClientWebSocket
$ws.ConnectAsync([Uri]$page.webSocketDebuggerUrl, [Threading.CancellationToken]::None).Wait(15000) | Out-Null
$script:cid = 0
function Cdp {
  param([string]$Method, [hashtable]$Params = @{})
  $script:cid++
  $msg = @{ id = $script:cid; method = $Method; params = $Params } | ConvertTo-Json -Depth 12 -Compress
  try { $ws.SendAsync([ArraySegment[byte]]::new([Text.Encoding]::UTF8.GetBytes($msg)), [Net.WebSockets.WebSocketMessageType]::Text, $true, [Threading.CancellationToken]::None).Wait(10000) | Out-Null } catch { return $null }
  $buf = New-Object byte[] 9000000
  while ($true) {
    $sb = New-Object Text.StringBuilder
    try { do { $r = $ws.ReceiveAsync([ArraySegment[byte]]::new($buf), [Threading.CancellationToken]::None); $r.Wait(90000) | Out-Null; $sb.Append([Text.Encoding]::UTF8.GetString($buf, 0, $r.Result.Count)) | Out-Null } while (-not $r.Result.EndOfMessage) } catch { return $null }
    $o = $sb.ToString() | ConvertFrom-Json -ErrorAction SilentlyContinue
    if ($o -and $o.id -eq $script:cid) { return $o }
  }
}
function V([string]$expr, [int]$ap = 0) { $r = Cdp "Runtime.evaluate" @{ expression = $expr; returnByValue = $true; awaitPromise = [bool]$ap; userGesture = $true }; if (-not $r) { return $null }; if ($r.result.exceptionDetails) { return "EX:" + $r.result.exceptionDetails.text }; return $r.result.result.value }
function Shot([string]$path) {
  $r = Cdp "Page.captureScreenshot" @{ format = "png" }
  if ($r -and $r.result.data) { [IO.File]::WriteAllBytes($path, [Convert]::FromBase64String($r.result.data)); "shot $path" } else { "shot FAILED" }
}
Cdp "Page.enable" | Out-Null
Cdp "Runtime.enable" | Out-Null
Cdp "Page.addScriptToEvaluateOnNewDocument" @{ source = "window.__errs=[]; window.addEventListener('error',e=>window.__errs.push(String(e.message))); window.addEventListener('unhandledrejection',e=>window.__errs.push('rej:'+String(e.reason&&e.reason.message||e.reason)));" } | Out-Null
Cdp "Page.navigate" @{ url = ("http://127.0.0.1:9334" + $Path) } | Out-Null
Start-Sleep -Seconds 12
"url=" + (V 'location.search')
"state1=" + (V '(()=>{try{const s=window.__uni3d&&window.__uni3d.surfaceState?window.__uni3d.surfaceState():null; if(!s) return "no-handle"; return JSON.stringify(s)}catch(e){return "EX:"+e.message}})()')
Start-Sleep -Seconds 10
"state2=" + (V '(()=>{try{const g=window.__driveProbe?window.__driveProbe():null; return g?JSON.stringify(g):(window.__uni3d&&window.__uni3d.surfaceState?JSON.stringify(window.__uni3d.surfaceState()):"no-probe")}catch(e){return "EX:"+e.message}})()')
"btn=" + (V '(()=>{const b=document.querySelector("#actDrive"); return b? b.textContent.trim():"no-btn"})()')
"errs=" + (V '(()=>{try{return (window.__errs||[]).slice(0,5).join(" || ")}catch(e){return e.message}})()')
Shot "D:\r47_cdp.png"
try { $ws.CloseAsync([Net.WebSockets.WebSocketCloseStatus]::NormalClosure, "d", [Threading.CancellationToken]::None).Wait(3000) | Out-Null } catch {}
try { & taskkill /PID $p.Id /T /F 2>&1 | Out-Null } catch {}
