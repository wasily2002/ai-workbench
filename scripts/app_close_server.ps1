# 本地关闭服务：页面右上角 ✕ 需要一个可信的本机通道来关掉 --app 窗口
# （浏览器的 window.close() 只允许关闭脚本自己 window.open 出来的窗口）。
# 只监听 127.0.0.1，只做一件事：收到 /close 就结束指定进程，然后退出。
param(
    [int]$Port = 47615,
    [int]$WatchPid = 0,
    [string]$ProfileDir = "",
    [int]$TimeoutHours = 12
)

$ErrorActionPreference = "Continue"
if (-not $WatchPid) { exit 1 }

$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://127.0.0.1:$Port/")
try { $listener.Start() } catch { exit 1 }

$deadline = (Get-Date).AddHours($TimeoutHours)

while ((Get-Date) -lt $deadline) {
    if (-not (Get-Process -Id $WatchPid -ErrorAction SilentlyContinue)) { break }   # 窗口已关闭，服务自然退出
    # 注意：必须复用同一个 BeginGetContext 句柄等待，反复调用 GetContextAsync 会丢请求
    $async = $listener.BeginGetContext($null, $null)
    while (-not $async.AsyncWaitHandle.WaitOne(1000)) {
        if (-not (Get-Process -Id $WatchPid -ErrorAction SilentlyContinue)) { break }
        if ((Get-Date) -ge $deadline) { break }
    }
    if (-not $async.IsCompleted) {
        if (-not (Get-Process -Id $WatchPid -ErrorAction SilentlyContinue)) { break }
        continue
    }
    $ctx = $listener.EndGetContext($async)
    $path = $ctx.Request.Url.AbsolutePath
    try {
        if ($path -eq "/close") {
            # 按 profile 目录结束所有 chrome 进程：Chrome 会把自己重启成新进程，
            # 启动时拿到的 PID 往往已经不是窗口进程。
            if ($ProfileDir) {
                Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue |
                    Where-Object { $_.CommandLine -like "*$ProfileDir*" } |
                    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
            }
            Stop-Process -Id $WatchPid -Force -ErrorAction SilentlyContinue
            $ctx.Response.StatusCode = 204
        } else {
            $ctx.Response.StatusCode = 404
        }
        $ctx.Response.Headers.Add("Access-Control-Allow-Origin", "*")
        $ctx.Response.Close()
    } catch { }
    if ($path -eq "/close") { break }
}

try { $listener.Stop(); $listener.Close() } catch { }
