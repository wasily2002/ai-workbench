# P3 验收回执：ViewMode 抽象 · FPS / 第三人称 / 俯视 / WebXR

> 依据《AI Workbench v5.0 实施单》P3。前置：P1（`71928c7`）、P2（`87593e3`）。
> 日期：2026-12-19

## 1. 交付物

| # | 文件 | 说明 |
|---|---|---|
| 1 | `hud/js/viewmodes/index.js` | `ViewModeManager`：`setMode(name)`、`update(dt)`、`onChange` 回调、`register()` 扩展、错误记录 |
| 2 | `hud/js/viewmodes/input.js` | `InputState`：键盘（含 E 交互）/ 鼠标拖拽 / 滚轮 / 手柄（双摇杆 + RT）/ `takeLook()` / `axis()` |
| 3 | `hud/js/viewmodes/fps.js` | `enter/update/exit/onInput`：眼高 3.4、fov 72、隐藏化身、pitch 放宽到 -0.6~1.0 |
| 4 | `hud/js/viewmodes/third.js` | 第三人称跟随：fov 58、距离 10–60、相机避让复用 `player.updateCamera` |
| 5 | `hud/js/viewmodes/topdown.js` | 俯视战术视角：高度 60–260、拖拽旋转、以玩家为中心平滑跟随 |
| 6 | `hud/js/viewmodes/vr.js` | WebXR：`navigator.xr.requestSession('immersive-vr')` + `renderer.xr.setSession`，`setAnimationLoop` 接管渲染，`selectstart` 前进 6m；不支持时抛错并由管理器回落 fps |
| 7 | `hud/js/planet/player.js` | 拆分 `updateBody` / `updateCamera`；`externalInput` 开关让 InputState 独占输入，避免双倍拖拽 |
| 8 | `hud/js/planet/scene.js` | 暴露 `step(dt)` / `start()`，供 XR `setAnimationLoop` 复用同一帧管线 |
| 9 | `hud/planet.html` | `?mode=fps|third|topdown|vr`（默认 fps）；顶栏视角徽章可点击循环切换；`window.__planet.viewmodes`；`body[data-mode]`/`data-cam` 供验收读取；全局 JS 错误落到 `#err` |
| 10 | `tests/test_viewmodes.py` | 13 条：文件存在、四接口声明、无 CDN、页面接线、`node --check` 全部 JS |
| 11 | 截图 | `docs/screenshots/hud-planet-fps.png`、`hud-planet.png`（第三人称）、`hud-planet-topdown.png` |

## 2. DoD 核对

| 项 | 结果 | 证据 |
|---|---|---|
| 统一 `enter/update/exit/onInput` 接口 | ✅ | 四个模块均导出四方法，`ViewModeManager.update` 统一驱动 |
| 输入抽象 InputState | ✅ | 键盘/鼠标/滚轮/手柄合流，Player 由 `externalInput` 切换数据源 |
| `/hud/planet.html?mode=` 支持 fps/third/vr | ✅ | 另有 topdown；默认 fps |
| VR 用 WebXR、不引新引擎 | ✅ | 直接 `navigator.xr` + three r128 `renderer.xr`，本地 vendored three，无 CDN |
| view 插件不改世界状态 | ✅ | 视角模块只操作 camera/输入，事件与 tick 全在服务端 |
| 不破坏既有页面 | ✅ | `pytest -q` **118 passed**；第三人称/星球页/插件页截图正常 |

实测（CDP 远程调试，非虚拟时钟）：

```
fps     我的星球 · FPS 视角   cam = 0,3,46
third   我的星球 · 第三人称    cam ≈ 0,15,78
topdown 我的星球 · 俯视        cam ≈ 0,105,104
vr      headless 无 XR → setMode('vr') 回落 fps，errors 记录 "WebXR 不可用"
```

> 截图方法：Edge `--remote-debugging-port=9445` + CDP `Page.captureScreenshot`，避免 `--virtual-time-budget` 与 rAF 冲突导致截到首帧空场景。

## 3. 复跑命令

```powershell
cd D:\wasily-work\ai-workbench
.\.venv\Scripts\python.exe -m pytest tests\test_viewmodes.py -q
.\.venv\Scripts\python.exe -m pytest -q
# 服务（8000 被其他项目占用时用 8010）
Start-Process .\.venv\Scripts\python.exe -ArgumentList '-m','uvicorn','app.main:app','--port','8010'
```

浏览器：`/hud/planet.html?mode=fps&world_id=w_lib_t_d2336071` → 点顶栏「FPS 视角」依次切 第三人称 → 俯视 → VR。

## 4. 偏离与遗留

- **D11 topdown 为新增视角**：规范只要求 fps/third/vr，俯视用于战术验收与后续星图对齐。
- **D12 VR 未做手柄射线交互**：仅会话进入 + 前进；手柄选择建筑/传送留到 P4 市场与多人大厅。
- **D13 化身仍程序化几何**：无外部贴图/模型，符合「不引大型资产」约束。
- **D14 `hud-planet-fps.png` 观感仍偏空**：FPS 下核心方尖碑占屏较大、地面无细节；属视觉打磨项，不阻塞接口验收。
- **待办**：`71928c7`、`87593e3` 与本 P3 提交仍未推送（`github.com:443` 不通），CI 未跑。
