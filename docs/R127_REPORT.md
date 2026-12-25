# R127：地表载具换穿梭机 + 引擎油门光 + 星系航线面板

## 一、结论

这一轮把「坐飞船飞出自己星球、在星际间穿梭访问其他星球」从**只剩一条跃迁键**补成一条完整可读的链路：

1. 地表那架塞斯纳 172 换成科幻穿梭机（叙事说的是飞船，画面不该还是螺旋桨通航机）；
2. 引擎光跟着油门走：巡航是一段淡青，满推拉出双层尾焰（外层青光 + 白热芯）；
3. 出太空即打开「星系航线」：所有星球 / 空间站按航程排序，点一行就锁定，F 跃迁；
4. 面板按游戏右侧栏做，打开时右下 HUD 按钮组整体让位，移动端直接淡出。

## 二、改动清单

### 2.1 `hud/universe3d.html`

**A. 载具（`shuttleMesh()` / `startAir()` / `stepAir()`）**

- 新增 `shuttleMesh()`：扁平泪滴机身（中段 2.9×0.86×7.6 + 前后椭球）+ 机腹抗热瓦带 + **三条 4.5 cm 蒙皮暗缝** + 尾段发动机舱 + 深色座舱罩 + 两侧短舱（前环蓝、后喷口暗、喷口光盘）+ 后掠三角翼（新增**翼前缘深色条**，白翼压在灰白蒙皮上否则读不出边界）+ 蓝色翼尖 + 双 V 垂尾 + 三条起落架 + 左红右绿航行灯。
- 材质按真机涂装拆档：主蒙皮 `0xccd3dc`（rough 0.54 / metal 0.20）、上部蒙皮 `0xa9b2be`、抗热瓦 `0x181c22`（rough 0.88）、结构件 `0x232830`。
  > R124 的白色塑料感不是配色错，是 metalness 0.42 在无环境的 SwiftShader 下无处可反 + 全机只有一个明度。
- 第二版复审的三处补充（第一版截图后改的）：
  1. **黑鼻锥**（真实航天飞机最认得出的特征之一），并用一块 1.9 m 宽的 `bayDoor` 上部舱门板做俯视明度差 —— 4.5 cm 的蒙皮缝在 200 m 外只有 1 px，等于没做；
  2. **短舱抬到 y 1.30**（机翼在 1.14），尾焰不再从机翼里穿出来；
  3. 座舱罩压扁拉长（0.38/1.95），从俯视的"蓝圆盘"改成前部一条风挡带。
- `startAir()`：`air.mesh = planeMesh()` → `air.mesh = shuttleMesh()`（`planeMesh()` 保留，回滚只需改这一行）。
- `stepAir()` 空中段新增油门驱动的引擎光：喷口盘 opacity `0.35→0.95`，尾焰锥长度 `0.30→1.60` 倍、opacity `~0→0.72`，白热芯 opacity `k³`；长度按锥高缩放（本地 Y 绕 X −90° 后对应世界 +Z），中心同步后移半增量，锥根始终贴喷口。

**B. 星系航线面板（HTML / CSS / JS）**

- HTML：`#routePanel`（「星系航线」列表 + 「当前」锁定信息 + 「跃迁（F）」）+ 右下 HUD 新增 `#btnRoute`（快捷键 M）。
- CSS：与场景抽屉同一套骨架，但按游戏右侧栏处理 —— `top:0;bottom:0;padding:52px 0 86px;width:min(348px,94vw)`；`body.route-open .hudctl{right:calc(min(348px,94vw)+12px)}`；≤720px 时 `body.route-open .hudctl{opacity:.14;pointer-events:none}`。
- JS：`routeRows()` / `renderRoute()` / `toggleRoute()` / `refreshRouteScale()` / `fmtKm()`。
  - **航程换算改成全星系统一**：原来每颗星球按自己的 `radiusKm/r` 换算，导致「4.2 万 / 6.3 万」看着像巧合、空间站还甩出 `820u`（同一列混两种单位）。现在取所有 world 的 `radiusKm/r` 中位数作为 km/单位，星球与空间站同口径。
  - **同名去重**：一批世界里「我的图书馆」能有 6 颗，按航程顺序加圈码 ①②③，否则玩家分不清点的是哪颗。
  - 点一行 = `lockTarget(t)`；`#routeGo` 与 F 都走 `warpToLocked()`；跃迁后面板即时刷新。
- `finishLaunch()`：出太空 toast 改为「按 M 打开星系航线选星球」，并自动 `toggleRoute(true)` —— 到了轨道还找不到目的地入口，等于没有这条路。
- 调试出口：`__uni3d.setAir({...})`（只在 `air.on` 时生效），给取证脚本改油门 / 姿态用，不参与正常操作。

### 2.2 `scripts/r127_shuttle.py`（新增）

CDP 取证：地表飞行档（含 `enterSurface` 兜底与较长等待）、HUD 净屏、满推尾焰、滚转 70° 看机腹与翼前缘、轨道档航线面板与行数/锁定文案。

## 三、回滚

```powershell
cd D:\wasily-work\ai-workbench
git checkout 979b3f6 -- hud/universe3d.html scripts/r127_shuttle.py
```
或只回载具：把 `startAir()` 里的 `shuttleMesh()` 改回 `planeMesh()`（函数都还在）。

## 四、走不通的路（别重复试）

- **追尾机位只能看到机背**：`CAM_MODES` 只有「第三人称追车 / 第一人称驾驶」，飞行时相机固定在机尾后上方，想要侧视只能靠设 `roll` 让机身滚起来；`__wbCamLock` 在地表档会被主循环重写，无效。
- **`r95_shot.py --port` 是 CDP 调试端口**，不是服务端口；传 8010（服务已占）会得到「chrome CDP 没起来」。
- 地表深链 `?fly=1&land=1` 有时在引擎 18 s 内没进地表（停在轨道档），取证脚本必须 `enterSurface()` 兜底 + 轮询 `surface().mode`。

## 五、已知问题（下一轮）

1. **蒙皮仍是纯色多段**：没有贴图分块线、编号、轻微脏污，近看仍偏"模型感"。方向：给机身一张 1024 分块线贴图（缝线 + 检修口 + 编号），配合 `worldUV` 按米展 UV。
2. **机腹抗热瓦只有滚转才可见**：默认追尾看不到，属视角限制而非缺陷，但着陆后第三人称绕机看应该能看到 —— 需要着陆态的环视机位。
3. **"连续穿大气层"仍是云层渐显 + 换场**（`prepareVeil` 云图 + `launchToOrbit` 6.2 s 状态机），没做天空由蓝到黑、星空淡入的连续过渡。
4. **航线表里的 km 是"美术尺度"**：由 `radiusKm / r` 中位比换算，不是轨道力学积分距离；只保证同一屏内可比，不承诺天文精度。
5. 轨道档飞船（`buildShip`）与地表穿梭机是两套模型，出太空时视觉上"换了船"。要么统一，要么在换场文案里明确"已换乘轨道船"。

## 六、验收命令

```powershell
cd D:\wasily-work\ai-workbench
& ".venv\Scripts\python.exe" scripts\r115_syntax.py          # 期望 bad blocks: 0
$env:WB_SHOT_DIR='D:\wbshots'; $env:TEMP='D:\wbshots\tmp'; $env:TMP='D:\wbshots\tmp'
& ".venv\Scripts\python.exe" scripts\r127_shuttle.py --port 9419
```
期望输出：`state: {"mode":"ground"}`、`air: {... "thr":0.72}`、`route rows: 14`，并生成 `r127-shuttle-fly-clean.png`、`-fly-thrust.png`、`-fly-bank.png`、`-orbit-route.png`。

## 七、本轮入库截图

| 文件 | 内容 |
| --- | --- |
| `docs/screenshots/r127-shuttle-fly.png` | 穿梭机在城市上空（俯视）：黑鼻锥、上部舱门板、双短舱在翼面之上、青色喷口 |
| `docs/screenshots/r127-shuttle-thrust.png` | 满推：两侧拉出双层尾焰（外层青光 + 白热芯） |
| `docs/screenshots/r127-shuttle-bank.png` | 滚转 70°：蒙皮暗缝、翼前缘深条、尾焰与短舱的上下关系 |
| `docs/screenshots/r127-orbit-route.png` | 出太空后的星系航线面板：14 个目的地按航程排序、同名加圈码、空间站同一 km 口径、右侧 HUD 让位 |
