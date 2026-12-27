# R149 报告：抓起来扔出去（物理交互第一次闭合到"人"）

日期：2026-12-27　仓库：`D:\wasily-work\ai-workbench`　基线：R148 `c295c72`

## 一、这一轮补的是什么

R148 让世界"有重量"——东西会掉、会停、摩擦按 μk 生效，但那是**旁观**：
玩家只能看着它掉，不能碰它。这一轮把玩家接进求解器：

- **按 Q：把眼前 6 m 内（视野 56° 锥）最近的东西拿起来**
- **再按 Q：沿视线扔出去**，拿着越久初速越大（蓄力 6 → 18 m/s）

关键在于**抛物不是画出来的**：抓取把刚体切成 `KinematicPositionBased`（位姿由玩家决定），
松手切回 `Dynamic` 并给一个初速，之后的弧线、落地、滑行、静止**全部由 Rapier 按当前行星的重力算**。
地球和火星扔同一个箱子，飞的距离不一样——这件事无法用插值伪造。

## 二、代码改动

| 位置 | 内容 |
|---|---|
| `hud/universe3d.html`（`R149 抓起来扔出去` 段） | `PHY.held/grabT`；`phyNearestGrabbable(maxDist)`（56° 锥 + 距最近打分）；`phyHoldTarget()`（相机前 2.2 m）；`phyGrab()`；`phyThrow(speed)`（蓄力 + 随机角速度）；`phyThrowTest(planet, speed, dropH)`（同初速斜抛对照） |
| `phyTick` | `held` 时写 `setNextKinematicTranslation` 跟随相机；`throwMode` 的物体不再进 `sqrt(2h/g)` 落地表（斜抛不适用该公式） |
| `phySetG(g)`（新增） | 换重力优先改 `World.gravity`，读回校验；对不上才 `phyBuildWorld()` 重建 |
| `PHY.last` 写入 | 加 `b.reported` 门控——同一物体只报第一次自由落体，拾起再松手不再污染"实测 vs 理论"读数 |
| 键位 | `KeyQ`（此前空闲）：`ground` 模式、非驾驶、非飞行时生效，`E`（进楼/扫街）与 `F`（上车）不动 |
| 提示 | `#surfHint` 与 `updateHint()` 两处文案加「Q 抓/扔」 |
| 取证口 | `__wbPhy.grab/throw/throwTest/nearest/diag`，`stat()` 增加 `held/heldLabel` |

## 三、取证（`scripts/r149_throw.py` → `RESULT THROW-OK`）

### 1. 对照实验：同初速 8 m/s、同落差 1.5 m，水平抛出

| 星球 | g (m/s²) | 实测飞行 | 理论 `sqrt(2H/g)` | 实测射程 | 理论射程 `v0·t` | 射程误差 | 施力方式 |
|---|---|---|---|---|---|---|---|
| 地球 | 9.807 | 0.5500 s | 0.5531 s | 4.400 m | 4.425 m | **0.6%** | `World.gravity` setter |
| 火星 | 3.721 | 0.8917 s | 0.8979 s | 7.133 m | 7.183 m | **0.7%** | 同上 |

射程比 **火星/地球 = 1.621**，理论 `sqrt(g⊕/g♂) = 1.623`。
如果抛掷是写死的抛物线，这两个射程会一模一样（比值 1.000）——这是最难造假的证据。

### 2. 产品路径：抽屉「放进世界」→ Q 拿起 → 停 1.2 s 蓄力 → Q 扔出

- 落地读数：`0.5000 s` vs 理论 `0.4947 s`（**误差 1.1%**），接触面 木-木
- 蓄力后初速 **18.0 m/s**（拿得久 → 上限），抛出方向 = 视线 `(0, −0.319, 0.948)`
- 逐 0.5 s 采样：`z 70.74 → 75.92 → 78.42 → 80.54 → 81.75 → 82.05`，
  水平位移 **11.51 m**，最后 `rest=true`（求解器判它睡着），落点贴地（中心 9.54，落地中心高度 9.32）

## 四、三个真坑

### 坑 1：`surface()` 返回的是快照副本，改它不动相机
`__uni3d.surface()` 每次 `return {...}` 新对象。想站到物体前面必须走
`__uni3d.pos(x, z)` + `__uni3d.view(pitch, yaw)`（`view` 的参数顺序是 pitch 在前）。
踩了一整轮 `grab: none-in-reach` 才发现：`diag()` 里 `eye=[0,10.7,96]`——人根本没动过。

### 坑 2：headless 里 rAF 被节流，物体会"卡在半空"
第一次量产品路径，2.2 s 只走出去 1.1 m，速度还挂在 7.4 m/s 不动——不是物理错，
是**页面不再跑帧**（`world.step()` 压根没被调用）。R148 没暴露这个问题，因为它用同步循环 step。
取证改成用页面自己的 `__wbPhy.tick(1/60)` 手动推进同一函数：位移立刻变成 11.5 m 并正常休眠。
线上 60 fps 走的是同一条 `tick`，不受影响。

### 坑 3：换重力别再重建世界
R148 的对照实验靠 `phyBuildWorld()` 重建 heightfield，在这台 15.8 GB / 空闲 2.9 GB 的机器上
会偶发让 headless 渲染进程连崩（`TargetClosedError: Page.wait_for_function`）。
R149 改成 `World.gravity = {x:0,y:-g,z:0}` 并读回校验，只有 setter 不可用时才重建。
重建次数从 4 次/轮降到 0。

## 五、截图

| 文件 | 内容 |
|---|---|
| `docs/screenshots/r149-held.png` | 箱子被拿到眼前 2.2 m（kinematic 跟随相机） |
| `docs/screenshots/r149-thrown.png` | 出手瞬间，箱子已离开检验位置朝街心飞 |
| `docs/screenshots/r149-landed.png` | 站远看落点：箱子躺在人行道边，与 4.6~11.5 m 的位移对得上 |

## 六、还没做（下一步候选）

- 车辆仍走静态摆放，没接 `DynamicRayCastVehicleController`（轮子半径/悬挂/轮胎摩擦要标定）
- 抓取只有"最近一件"，没有堆叠时的选择环、也没有双手/投掷力度条 UI
- 抛出的物体落地后不会滚下路缘（车行道与人行道的高差目前只有物理地面，没有路缘 collider）
- 世界数据集 `POST /api/worlds/{id}/delta` 端到端签名仍未验收
