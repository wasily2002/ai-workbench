# 窗口几何：让 AI Workbench 的 --app 窗口可拖拽缩放，并记住上次的位置/大小
# 用法（由 launch.ps1 后台启动）：
#   window_geometry.ps1 -ProfileDir <dir> -DefaultWidth 1100 -DefaultHeight 760
# 行为：找到属于该 profile 的 Chrome 窗口 → 应用上次几何（首次用默认值并居中）
#       → 保证 WS_THICKFRAME / WS_MAXIMIZEBOX（可拖边缩放、可最大化）
#       → 之后每 2 秒采样一次，写回 %LOCALAPPDATA%\AIWorkbench\window.json
param(
    [Parameter(Mandatory = $true)][string]$ProfileDir,
    [int]$DefaultWidth = 1100,
    [int]$DefaultHeight = 760,
    [int]$TimeoutSeconds = 40
)

$ErrorActionPreference = "Continue"

Add-Type -AssemblyName System.Windows.Forms
Add-Type -Namespace WbWin -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr l);
public delegate bool EnumWindowsProc(IntPtr h, IntPtr l);
[DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
[DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
[DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
[DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
public struct RECT { public int L, T, R, B; }
'@

function Get-WindowRect([IntPtr]$h) {
    $r = New-Object WbWin.Native+RECT
    if ([WbWin.Native]::GetWindowRect($h, [ref]$r)) { return @{ X = $r.L; Y = $r.T; W = $r.R - $r.L; H = $r.B - $r.T } }
    return $null
}

# 找属于本 profile 的 Chrome 窗口（Chrome 可能把自己重启成新进程，按命令行匹配最稳）
# 注意：枚举回调是原生委托，闭包变量不可靠，统一用脚本作用域变量传递
function Find-AppWindow {
    $script:targetProfile = $ProfileDir.TrimEnd('\')
    $script:targetPattern = '*' + $script:targetProfile + '*'
    $script:foundHwnd = [IntPtr]::Zero
    $cb = [WbWin.Native+EnumWindowsProc] {
        param($h, $l)
        if ($script:foundHwnd -ne [IntPtr]::Zero) { return $false }
        if (-not [WbWin.Native]::IsWindowVisible($h)) { return $true }
        $cls = New-Object System.Text.StringBuilder 128
        [void][WbWin.Native]::GetClassName($h, $cls, 128)
        if ($cls.ToString() -ne 'Chrome_WidgetWin_1') { return $true }
        $sb = New-Object System.Text.StringBuilder 256
        [void][WbWin.Native]::GetWindowText($h, $sb, 256)
        if (-not $sb.ToString()) { return $true }
        $wp = 0
        [void][WbWin.Native]::GetWindowThreadProcessId($h, [ref]$wp)
        try { $p = Get-Process -Id $wp -ErrorAction Stop } catch { return $true }
        if ($p.ProcessName -ne 'chrome') { return $true }
        $cl = (Get-CimInstance Win32_Process -Filter "ProcessId=$wp" -ErrorAction SilentlyContinue).CommandLine
        if ($cl -and ($cl -like $script:targetPattern)) { $script:foundHwnd = $h; return $false }
        return $true
    }
    [void][WbWin.Native]::EnumWindows($cb, [IntPtr]::Zero)
    return $script:foundHwnd
}

# 让窗口真的能被拖边改大小 + 最大化（有的 Chrome 应用窗口缺这两个样式位）
function Enable-Resize([IntPtr]$h) {
    $GWL_STYLE = -16
    $s = [WbWin.Native]::GetWindowLong($h, $GWL_STYLE)
    $need = $s -bor 0x00040000 -bor 0x00010000 -bor 0x00020000   # THICKFRAME | MAXIMIZEBOX | MINIMIZEBOX
    if ($need -ne $s) {
        [void][WbWin.Native]::SetWindowLong($h, $GWL_STYLE, $need)
        [void][WbWin.Native]::SetWindowPos($h, [IntPtr]::Zero, 0, 0, 0, 0, 0x0020 -bor 0x0001 -bor 0x0002 -bor 0x0004)  # FRAMECHANGED|NOSIZE|NOMOVE|NOZORDER
    }
}

$StateDir = Join-Path $env:LOCALAPPDATA "AIWorkbench"
$GeoFile = Join-Path $StateDir "window.json"
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null

# ---- 等窗口出现 ----
$hwnd = [IntPtr]::Zero
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    $hwnd = Find-AppWindow
    if ($hwnd -and $hwnd -ne [IntPtr]::Zero) { break }
    Start-Sleep -Milliseconds 400
}
if (-not $hwnd -or $hwnd -eq [IntPtr]::Zero) { exit 0 }

Enable-Resize $hwnd

# 位置/大小由 launch.ps1 通过 --window-size/--window-position 直接交给 Chrome
# （Chrome 启动时会用自己记住的 bounds 覆盖后设的窗口位置，所以这里只负责“可缩放 + 记忆”）

# ---- 持续采样并写回，用户拖边/最大化都会记住 ----
$last = ''
function Get-HwndPid([IntPtr]$h) {
    $p = 0
    [void][WbWin.Native]::GetWindowThreadProcessId($h, [ref]$p)
    return $p
}

while ($true) {
    $wp = Get-HwndPid $hwnd
    if (-not $wp -or -not (Get-Process -Id $wp -ErrorAction SilentlyContinue)) { break }
    $r = Get-WindowRect $hwnd
    if (-not $r) { break }     # 窗口已销毁
    $max = [bool][WbWin.Native]::IsZoomed($hwnd)
    $json = (@{ x = $r.X; y = $r.Y; w = $r.W; h = $r.H; max = $max } | ConvertTo-Json -Compress)
    if ($json -ne $last) {
        Set-Content -Path $GeoFile -Value $json -Encoding ascii
        $last = $json
    }
    Start-Sleep -Seconds 2
}

