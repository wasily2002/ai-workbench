# 桌面窗口：可拖拽缩放 + 记住大小

## 现象

双击桌面「AI Workbench」后窗口固定成一个尺寸，拖边框改不了大小；关掉重开又回到同一个尺寸。

原因有两层：

1. `scripts/launch.ps1` 每次都用 `--window-size=1000,620` 硬写尺寸，用户改过的大小下次启动被覆盖 —— 表现就是"改不了"。
2. 早期还用 `--window-position=180,120` 写死位置。Chrome 启动时会用自己 profile 里记的 bounds 复写，多显示器/分辨率变化后窗口可能被丢到屏幕外（实测出现过 `y=-1440`），边框根本抓不到。

## 现在的行为

| 环节 | 做法 |
|---|---|
| 首次启动 | 默认 1100×760（工作区装不下时取 90%），居中 |
| 之后启动 | 读 `%LOCALAPPDATA%\AIWorkbench\window.json`，把上次的 x/y/w/h 夹到当前显示器工作区后，通过 `--window-size` / `--window-position` 直接交给 Chrome；上次最大化则加 `--start-maximized` |
| 运行期 | `scripts/window_geometry.ps1` 后台守护：找到属于该 profile 的 Chrome 窗口，补齐 `WS_THICKFRAME`（拖边框缩放）、`WS_MAXIMIZEBOX`、`WS_MINIMIZEBOX`，之后每 2 秒采样一次几何并写回 json |
| 关闭 | 页面右上角 ✕ 走 `127.0.0.1:47615/close`；几何在关闭前已持续落盘，用窗口右上角 × 关闭也一样记住 |

## 验收

```powershell
# 1) 启动
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\launch.ps1

# 2) 拖窗口边框改大小 / 点最大化，然后关掉重开：窗口应保持上次大小
Get-Content "$env:LOCALAPPDATA\AIWorkbench\window.json"
# 期望形如 {"x":430,"y":250,"w":1360,"h":880,"max":false}

# 3) 窗口样式里应有缩放入口
#    thick=True maxbox=True（0x00040000 / 0x00010000）
```

`tests/test_launcher.py` 锁住这两点：几何脚本必须带 THICKFRAME/MAXIMIZEBOX 与 `window.json`，启动器必须拉起守护脚本。

## 已知边界

- 只处理 Chrome/Edge（Chromium 内核）。本机 Edge 起不了窗口，实际走 Chrome。
- 多显示器换屏后旧坐标会被夹回主屏工作区，不会留在屏幕外。
- Chrome 的窗口标题条是浏览器自绘的，无法去掉；因此"无边框"只做在页面内（登录面板），窗口本身保留系统标题栏与缩放边框。
