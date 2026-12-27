# R159 · 热更新：改文件即换代，人不挪窝

> 用户指令：「以热更新方式迭代」。
> 一句话结论：现在改 `hud/universe3d.html`（甚至改 `app/*.py`）之后，**不用关页面、不用重启服务、不用手动刷新**——
> 页面自己在 **1–3 s 内**换到新版本、自己把地表要回来、把你**站的坐标、朝向、俯角、在不在车里**全部接回去，
> 并弹一条 `已热更新 · R159 · 站位已接上`。

## 1. 为什么要做

此前每一轮迭代的循环是：改文件 → 关掉页面 → 重启 uvicorn → 重新进世界（世界生成 + 建城 + 落地 30–60 s）→ 走回原来那个街角 → 再截图。
**真正干活的时间占比很低，绝大部分时间在"走回去"**。R159 把这段全部砍掉。

## 2. 链路（三段，各自有独立证据）

| 段 | 做法 | 位置 |
| --- | --- | --- |
| ① 版本信号 | `GET /api/hud/version?path=universe3d.html` 返回文件的 **size / mtime / 内容 sha1 前 12 位**；`all=1` 把 hud 下所有 html 合成一个组合版本（多页一起换代的入口）。用内容哈希而不是 mtime：`git checkout`、整体复制都会把 mtime 整片刷新，内容不会骗人 | `app/hud_hot_api.py` |
| ② 前端换代码 | 页面每 **3 s** 问一次上表；版本一变，把 `planet / px / pz / pitch / yaw / driving` 写进 `sessionStorage`，`location.replace` 到带 `v=<新版本>` 的同一地址（保留 `tier`、`land` 等其余参数）。`document.hidden` 时不换代，切回来再换 | `hud/universe3d.html` · `hotClient()` |
| ③ 回来接站位 | 新页面**自己把地表要回来**（见 §4.1），落地后每 250 ms 用 `U.pos()/U.view()/U.drive()` 把站位写回去，直到「我们写之前」引擎的值连续 6 帧都等于目标（settled）才停 | 同上 |

服务侧不需要重启的原因：`/hud` 是 `StaticFiles` 挂载，改完文件下一次请求就是新内容；
`main.py` 的 `no_store_html` 中间件已经给 `.html` 加了 `no-store`，浏览器不会拿旧缓存。
`app/*.py` 走 uvicorn `--reload`（`scripts/serve_dev.ps1`，**只监控 `app`，不要加 `--reload-dir hud`**，
否则改 html 会重启整个服务，热更新反而断）。

## 3. 验收（`scripts/r159_hot.py`，两条场景）

判据全部要真：URL 带新 `v=` / `reloads ≥ 1` / `settled === true` / 站位差 < 1 m / 视角差 < 0.05 rad /
`__wbHot.ver` 等于接口新版本（即"新内容确实生效"，不是旧页面自说自话）。

```
walk  换到新一代 2.1 s | reloads 1 | resumed 1 | settled true
      pose0 {px 18, pz 62, yaw 0.6, pitch -0.05}  pose1 {px 18, pz 62, yaw 0.6, pitch -0.05}
      dpx 0.00  dpz 0.00  dyaw 0.000 | ver==apiVer 4a7d04ec34f9 | 新内容已上服 true
      toast「已热更新 · R159 · 站位已接上」
drive 换到新一代 1.0 s | driving true（仍在车上）| 车位移 dcx 0.00 dcz 0.00 | settled true
RESULT {"ok": true, ...}
```

- `r159-walk-before.png` → `r159-walk-after.png`：**同一机位**（街角、绿车、玻璃房）换代前后各一张，后者底部是 `已热更新 · R159 · 站位已接上`。
- `r159-drive-after.png`：开车状态下换代，回来仍是第三人称车内视角、车还在车行道上，HUD 轴荷 52/48。

## 4. 踩到的三个坑（都已修，记下来防复发）

### 4.1 `?land=1` 并不会自己落地
`enterSurface()` 只把 `mode` 置成 `descent`，落地完成靠 `stepSurface` 的计时分支；而「进站后自动落」这条
在 mid/high 档的初始化路径里**根本没被触发**（历史截图脚本 `wb_shot.goto_world` 一直是自己手动调 `enterSurface` 才进的场，所以这个洞一直被掩盖）。
换代后页面若只靠 URL 上的 `land=1`，就永远停在 `mode: 'idle'`（实测 60 s 不动）。
**修法**：热更新客户端自己落地——`HOT.state.planet` 记下星体 id，轮询 `targets()`，有货就 `enterSurface(t)`。

### 4.2 `__uni3d.surface()` 返回的是快照副本，写它等于扔进垃圾桶
```js
surface: () => ({ active: surface.active, mode: surface.mode, px: surface.px, ... })   // ← 新对象
```
第一版客户端往 `S.px = 18` 上写，写了 20 次页面里一无所有，`trace` 却显示"每次读到的都是 (0,96)"。
排查方式：给 `surface` 的 `px/pz` 装 setter 陷阱抓调用栈 —— **抓到 0 次写入**，说明写的根本不是那个对象。
**修法**：只走真正改状态的出口 `U.pos(x, z)`（顺带重算 `py = standY + eye`）、`U.view(pitch, yaw)`、`U.drive(true)`；
读状态继续用快照。

### 4.3 同步版 Playwright 里 `time.sleep()` 会让页面 fetch 悬住
验收脚本用 `time.sleep(1)` 轮询时，页面那边的版本检测要等 **40 s / 120 s**（正好等于循环总时长）：
同步 API 只在调用时才 pump 连接，`ctx.route("**/*")` 的回调因此排队，页面的 `fetch` 一并发不出去。
**修法**：等待必须用 `page.wait_for_timeout()` + `page.evaluate()`，不要用 `time.sleep()`。换成 pump 之后，
换代时间稳定在 **1–3 s**，与设计值（轮询 3 s）一致。

## 5. 现在的迭代姿势

```powershell
# 起服务（只监控 app：改 py 自动重载，改 html 由页面自己换代）
powershell -File scripts\serve_dev.ps1

# 之后随便改 hud/universe3d.html，浏览器里那一页：
#   1–3 s 后自己换到新版本 → 回到同一颗星 → 站回原坐标、原朝向、原车 → 弹「已热更新」
```

验收：`& .venv\Scripts\python.exe scripts\r159_hot.py`（约 6 分钟，含两次世界重建）。

## 6. 仍未做

- 换代只覆盖 `surface.mode` 为 `ground` / `orbit` 的时刻；**太空/星系视角、飞行中、时间轴回放中会跳过**（`HOT.skipped` 计数），没有"回放中也热更新"的语义。
- 只接 `hud/universe3d.html` 单页；`all=1` 的多页组合版本接口已就位但未接前端。
- `?v=` 只是 cache-buster，不参与任何校验；页面并不知道自己跑的是不是最新版本（`HOT.ver` 仅在换代码那一刻对齐）。
- 站位只存单点，**不存历史轨迹 / 车流相位**：换代后车流、行人、信号灯会从初始状态重来。
- 换代期间正在播的 toast / 抽屉展开态 / 精灵对话上下文都不保留。
- `app/*.py` 的热重载会重启进程，正在跑的长任务（世界生成请求）会被掐断一次。
