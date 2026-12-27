# R158：车轮回到路面上 —— 铺装层与地形层分家

## 用户报的问题

> 车轮子都跑地面下边去了

不是"轮子没画"，是**整车被放低了一层**：轮胎整个埋进沥青里 0.32 m，只从侧面露一条黑边，
看上去就是"车没有轮子 / 轮子在地下"。

## 根因

城区铺装（车行道、人行道、标线）是**独立一层 mesh**，由 `buildStreet` 铺在地形之上：

| 层 | 高度（实测实例矩阵 y） | 出自 |
|---|---|---|
| 地形面 | 8.999（`cityY` = 9.000） | `surfaceHeight` / `groundY` |
| 路缘石 | 9.14 | `buildStreet` |
| 人行道面 | 9.20 / 9.22 / 9.24 | `walk` = `cityY+0.20` |
| **南北向沥青** | **9.34** | `road` = `cityY+0.34` |
| **东西向沥青** | **9.38** | 同上 +0.04 防路口叠层 z-fighting |
| 标线 | 9.40 / 9.42 / 9.44 | `line` = `cityY+0.40` |

而"站在街上的东西"全部还按 R105 的旧口径放在 `groundY()+0.02`：

- R105 时路面确实在 `cityY+0.02`，把停放车从 `+0.34` 降到 `+0.02` 是对的；
- R107 把沥青整体抬到 `cityY+0.34`（沿 x 的路再 +0.04），**没有人回头改车**。

于是：车流 / 停放车 / 玩家车物理地面 / 行人 全在 9.02，沥青在 9.34 → 埋 0.32 m。
玩家车更糟：`phyFloorY` 用 `cityY+0.23`，埋 0.11 m。

## 改法

新增**街面高度函数**（`groundY` 正下方），把"车脚踩哪一层"收成一处：

```js
const STREET_HALF = 7.0;                       // 车行道半宽 7 m
function deckY(x, z, onRoadOnly) {
  const c = surface.cityY;
  const r = Math.hypot(x, z);
  if (!onRoadOnly && r > (surface.cityR || 900) * 1.08) return groundY(x, z) + 0.02;
  const st = CITY_ROAD_STEP;                   // 120 m 一个路口
  const dx = Math.abs(x - Math.round(x / st) * st);
  const dz = Math.abs(z - Math.round(z / st) * st);
  if (dz < STREET_HALF) return c + 0.38;       // 东西向路面
  if (dx < STREET_HALF) return c + 0.34;       // 南北向路面
  return c + 0.23;                             // 人行道
}
function standY(x, z) { return Math.max(groundY(x, z) + 0.02, deckY(x, z)); }
```

接入点（全部改为踩铺装层）：

| 位置 | 原来 | 现在 |
|---|---|---|
| `stepTraffic` 车流 `gy` | `groundY(x,z)` | `deckY(x,z,true)` |
| 车流车身/车顶/后视镜矩阵 | `gy + 0.02` | `gy`（`writeWheels` 的轮心是 `gy+CAR_R`、半径也是 `CAR_R`，车身再抬 2 cm 就埋 2 cm） |
| `buildParkedCars` 停放车 | `surface.cityY + 0.02`（全局 y0） | 逐车 `deckY(x,z,true)`（车身、四轮、接触阴影一起） |
| `applyHistory` 回放 | `groundY` | `deckY(x,z,true)` |
| 行人 `pedY` + 回放行人 | `max(groundY+0.02, cityY+0.23)` | `max(groundY+0.02, deckY)`（过街走上沥青不再陷 0.15 m） |
| `phyFloorY`（heightfield / 玩家车起车） | `max(groundY+0.02, cityY+0.23)` | `max(groundY+0.02, deckY)` |
| 玩家相机眼高（落地 / 下车 / `pos()`） | `groundY + eye` | `standY + eye` |
| `surface.carMesh` 初始落位 / 精灵造车 | `groundY` | `deckY + 0.02` |
| 车流避让/行人的"是否飞在天上"窗口 | `groundY` | `deckY` |

`onRoadOnly` 是给车流用的：车流能开到 `cityR*0.95` 的角上（hypot 会超 `cityR*1.08`），
若走城界门槛，车到边界会整辆掉 0.42 m。车在路上就永远在铺装面上，不该被城界管。

## 验收（`scripts/r158_deck.py`）

`RESULT {"ok": true, "cars": 8, "parked": 460, "badCar": 0, "badPark": 0, "hitNS": true, "hitEW": true, "sink": 0, "float": 0, "tyreSets": 2, "rigCy": 0.547, "deckNS": 9.34, "deckEW": 9.38, "cityY": 9}`

| 判据 | 结果 |
|---|---|
| 车流 `c.gy` 与 `deckY` 逐车一致（≤1 mm） | 0 辆越界 |
| 460 辆停放车落位 y 等于 9.34 / 9.38 | 0 辆越界 |
| `deckNS/deckEW` 能命中场景里真实存在的平面层 | NS ✓ / EW ✓ |
| **轮胎几何**：轮底 = 轮心 y − 轮胎半径（几何包围盒高 0.68 = 2×CAR_R） | 120 辆车流（480 个胎）+ 460 辆停放车（1840 个胎）**全部** 在 9.345–9.385，偏离 >5 cm 的 **0** 个 |
| 玩家物理车落地后车身中心高出路面 | +0.547 m（轴距/悬挂合理，不再埋 0.11 m） |

灯语（R157）无回归：车流沿用同一 `gy`，灯组矩阵跟着车身走。

截图：

- `r158-deck-side.png` —— 正侧视，前后两个轮子都在沥青面上，轮拱开口对齐，侧裙离地；
- `r158-deck-close.png` —— 近距 3/4，轮辋/轮心可见，轮底压住路面；
- `r158-deck-chase.png` —— 玩家车第三人称，车正坐在车行道上（此前整辆陷 0.11 m）。

## 本轮新增的取证出口

- `__wbVeh.decks()`：`cityY / step / deckNS / deckEW / deckWalk / terrain / carR / trafficN / parkedN / parked[] / cars[]`
- `__wbVeh.deckAt(x, z)`：按车流口径算街面高度（取证时用作"路面真值"）

## 仍未做

- 路口处东西向路面比南北向高 4 cm（防叠层），一辆车横跨路口时前后轮脚下差这 4 cm；
  真实做法是路口做渐变/共用一张面，本轮只是把容差写进判据（5 cm），没改几何。
- 铺装层高度仍是硬编码在 `buildStreet` 与 `deckY` 两处（`+0.34 / +0.38 / +0.20`），
  改路面高度要同时改两处 —— 后续应收成一组常量 `STREET_Y`。
