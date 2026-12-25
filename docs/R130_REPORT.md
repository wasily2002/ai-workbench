# R130 · 曲速抵达收口（目标星逼近 + 抵达横幅）

R129 解决了「穿梭有没有过程」，但收尾仍然只有一句 toast：玩家跃迁完，画面里一堆星球，
不知道自己到的是哪一颗、能不能下去、下一步按什么。R130 把这一段补成一次可读的**抵达**。

## 一、本轮改动

| # | 改动 | 位置 |
|---|---|---|
| 1 | 曲速中段「目标星迎面逼近」：`.warpfx .tgt` 合成层球体，颜色 / 贴图跟着目标星走 | CSS ~200 行、`warpPaintTgt()` |
| 2 | 抵达横幅 `#arriveBanner`：名字 + 类型 + 世界半径 + 剩余距离 + 三行按键 | CSS + `arriveBanner()` |
| 3 | 抵达机位改为**正对目标星**（`arrive.yaw0 = atan2(-dx,-dz)`），环绕幅度 0.85π → 0.42π | `updateCamera` / `warpToLocked` |
| 4 | 跃迁后刷新目标详情面板（"距我"不再停留在旧值） | `warpToLocked` |
| 5 | 曲速提示条移到画面下缘（避开 toast） | CSS `.warpTip` |
| 6 | 取证脚本 `scripts/r130_arrive.py`（比 r129 多验逼近球与横幅） | 新增 |

## 二、逼近球：从「塑料球」到「真地球贴图」

这一块改了四版才成立，每版的问题都值得记：

| 版 | 做法 | 拍出来的问题 | 修法 |
|---|---|---|---|
| v1 | 56vmax 纯色径向渐变球，84%→100% 全程渐隐，`mix-blend-mode:screen` | **整屏蒙了一层灰雾**，读不出球，像镜头光斑 | 渐隐起点从 84% 推到 92%（边缘必须硬），去掉 screen 混合 |
| v2 | 44vmax、硬边 + 内阴影做明暗交界 | 球体读出来了，但**纯色大蓝球摆在真地球旁边**，一眼塑料 | 见 v3 |
| v3 | 类地行星改用仓库里真实贴图 `/hud/tex/earth_day_8k.jpg`（+ 亮部径向渐变 + 暗侧内阴影） | ✅ 有大陆、云、明暗交界，和旁边真星球同一套画面语言 | — |
| v4 | 球最大只到 scale 0.82（≈450 px），68% 后快速淡出 | 避免"假球占满屏"和真星球打架 | — |

配色表 `TG_COL` 覆盖 earth / ocean / desert / ice / volcanic / gas / mars，空间站直接不显示球。

## 三、抵达机位的数学

相机的 orbit 位置是 `ship + (sin yaw, cos yaw) * d`，看向船，所以**视线方向 = −(sin yaw, cos yaw)**。
要让抵达第一帧正对目标星：`yaw = atan2(−(t.x − ship.x), −(t.z − ship.z))`。

之前 `arrive.yaw0 = cam.yaw`（沿用当前朝向），实测拍出来目标球被画面右边缘切掉（`r130-arrive` 前几版）。
同时环绕幅度从 0.85π 收到 0.42π —— 抵达要的是"绕着目标星转半圈"，不是"自己转一大圈"。

## 四、两个坑（写下来免得重犯）

1. **`transition` 淡入在 headless 里不推进**。`.arrive` 原本用 `transition:opacity .55s`，取证读到
   `op:"0"`、截图里横幅整块消失。改成不带 transition 的类切换（HUD 横幅瞬时出现完全可接受）。
2. **横幅 3.6 s 自动收起 vs 截图 2–4 s**。SwiftShader 截一张图要 2–4 s，等拍完横幅已经走了。
   加 `window.__arriveHold` 取证钩子（只在取证时置位，玩法代码永不写它）。

另外：`__warpPose` 会让横幅和曲速帧叠在同一张图上（`__arriveHold` 把它一直挂着），
取证脚本在定帧前显式 `classList.remove('on')`。

## 五、实测（`D:\wbshots\r130i.log`）

```
banner: {"on":true,"op":"1","name":"抵达 · 我的图书馆",
         "sub":"类地行星 · 半径 2,100 km · 距目标 1.1 万 km",
         "keys":"E 下潜着陆 M 航线 F 再跃迁","h":163}
fx-a: tgOp 0.672 tgTr matrix(0.357)   ← 远处一颗星
fx-b: tgOp 0.634 tgTr matrix(0.543)   ← 靠近
fx-c: tgOp 0.257 tgTr matrix(0.717)   ← 冲出画面（交给星流与热核）
hudOp: 1 → 0.14（曲速期间右侧功能键让位）
exceptions: []   blocks: 1 / bad blocks: 0
```

详情面板「距我 1.1 万 km」与横幅一致（修复前是 4.2 万 km 的旧快照）。

## 六、产物

- `docs/screenshots/r130-approach-a.png` — 逼近 0.72 s：真地球贴图球在星流中心，两侧是真星球
- `docs/screenshots/r130-approach-b.png` — 逼近 1.05 s：球最清楚，明暗交界 + 云
- `docs/screenshots/r130-approach-c.png` — 逼近 1.42 s：球开始冲出去
- `docs/screenshots/r130-arrive.png` — 抵达横幅 + 正对目标星 + 详情面板距离已更新
- `scripts/r130_arrive.py`

## 七、仍然没有的（下一轮候选）

1. 逼近球只有类地行星用真贴图，沙漠 / 火山 / 冰封还是纯色渐变（缺对应贴图）。
2. 曲速与抵达都没有声音。
3. 抵达后 `arrive` 环绕 2.6 s 期间玩家不能操作（键盘被 `arrive.on` 抢），没给"跳过"入口。
4. 星球轨道线仍不存在（`targets` 只有 `x/z/r`，没有轨道参数），星系图与近轨只能用直线航迹。
5. 精灵（世界档）仍缺眼帘 / 布纹 / 肘关节；世界数据集仍只写 localStorage。
