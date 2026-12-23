# R66 · 星球是「真球」：三档 LOD + 海面高光 + 轨道相机 + 手机端可用性

## 这一轮要解决的问题

用户的判定标准只有一句：「星球不像 Google 地球」。

对照截图确证了根因，并且不是贴图质量的问题：

| 现象 | 真实原因 |
| --- | --- |
| 轨道上每颗星是一枚压暗的圆图，像贴了一墙邮票 | LOD 只有两档（`chain` 链上快照精灵 / `engine` 引擎实时）。轨道档一律画 `chainSprite()`，而它为了表达「这是链上快照」被刻意压暗并加了 `⛓ CHAIN · #N` 角标 |
| `hud/tex/` 里的 day / clouds / normal / specular 四张真贴图 R48 就接好了，却看不见 | 同上：精灵档不画 mesh，`applyEarthTextures()` 没有执行机会 |
| 地球没有海面反光、大气是一圈死蓝 | `specular_2048.jpg` 只被当亮度参考，没有进 roughness 通道 |
| 只能跟在飞船屁股后面看，无法绕一颗星看 | 相机只有「跟随飞船」一种模式，`dist` 是全局缩放 |
| 手机上 5 块面板把星球整块盖住 | 所有面板都按桌面固定尺寸绝对定位，没有断点 |

## 做了什么

### 1. LOD 三档：`chain` / `globe` / `engine`

`setPlanetLod()` 里 `showChain = lod === 'chain'`，真球 mesh、云层、大气、光环在 `globe` 与 `engine` 下都可见。

`updatePlanetLods()` 的新判定：

```
引擎真离线 → chain
否则 d < r*14 → engine（引擎实时渲染）
否则          → globe （星球本体：真图 + 云 + 大气）
```

进档 `r*14` / 出档 `r*19` 的滞回沿用原值，避免边界抖动。这样「远看是一颗真地球，近了换成引擎实时」是一条连续的观看路径，而不是"贴邮票 → 突然变球"。

### 2. 海面高光：specular → roughnessMap

新增 `invertToRoughness(img)`（1024×512 canvas）：取亮度反相压到 **46–255**，再挂成 `m.roughnessMap`，`m.roughness = 1.0`、`m.metalness = 0.0`。

下限 46（≈0.18）是关键：第一版按 `(1-spec)*255` 直接反相，roughness 到 0，等于把海面做成镜子，太阳反光烧成一块纯白斑（`D:\tmp-wb\r66-app4.png` 可复现）。口径是「一条能看出地球曲率的高光带」，不是镜子。

### 3. 大气边缘光

`atmosphereMesh()`：`uPow` 3.4 → **3.0**，`uStrength` 1.15 → **1.32**。中途试过 2.8 / 1.55，截出来是厚蓝圈，回收到 3.0 / 1.32。

### 4. 轨道相机

新增 `const viewOrbit = { target, dist, R }`。`updateCamera()` 在 `viewOrbit.target` 存在时绕该点环绕并 `lookAt` 它；滚轮缩放 `viewOrbit.dist`（下限 `R*1.25`，上限 `R*90`）。

`resetCamera()` 成为唯一归位入口（清 `viewOrbit` + 恢复 `cam.dist = 300` 并回飞船），`KeyH` 与「视角归位」按钮都改调它 —— 之前两处各写一份，改一处就会不同步。

### 5. 深链：`?view=orbit|approach&focus=<world_id|index>`

`applyViewDeepLink()` 在 `loadUniverse()` / `loadState()` 之后执行：把飞船放到星体某方位外侧、`cam.yaw = ang + π`、`cam.pitch = 0.18`，并设 `viewOrbit.target / R`，`approach` 距离 `r*2.6`、`orbit` 距离 `r*6.5`，同时 `lockTarget()` + toast「滚轮缩放 · H 回飞船」。

这条深链同时是无头验收通道：项目里没有 puppeteer/playwright，headless Chrome 不能 eval JS，只能靠 URL 参数把页面推到指定状态。

### 6. 详情面板「数据来源」三态

`engine → 引擎实时渲染`、`globe → 星球本体（真图 + 云 + 大气）`、`chain → 仅链上快照（引擎离线）`。用户一眼能分清"我看到的是贴图还是引擎算的"。

### 7. 手机端（≤760px）可用性

之前 500×900 截图上，一颗地球被「目标详情」整块盖住 —— 手机上根本看不到星球。新增断点：

- `.status / .missions / .events / .radar-wrap / .lodtip / .hint` 全部让位（隐藏）；
- `.detail` 改为贴底可滚动卡（`max-height:40vh`），把画面顶部 55% 还给星球；
- `.actionbar` 单行横滚（`nowrap` + `overflow-x:auto`），按钮不再被挤成竖排两行；
- `.lockbar.show` 隐藏（和详情卡内容重叠，且按钮与 actionbar 重复）；
- toast 改到画面下缘，不再压住星球中心。

一个 CSS 细节值得记：最初写 `.actionbar .btn{flex:0 0 auto}` 无效 —— actionbar 里是裸 `<button>`，没有 `.btn` class，按钮仍被 flex 压缩到换行。改成 `.actionbar button` 才生效。

## 验收证据

| 文件 | 说明 |
| --- | --- |
| `docs/screenshots/r66-globe-desktop.png` | 1440×900 `?view=approach`：蓝弹珠地球，非洲/南美、云层、大气边缘光、大西洋海面高光 |
| `docs/screenshots/r66-orbit-desktop.png` | 1440×900 `?view=orbit`：远档 globe，地球作为一颗球悬浮在星空，详情面板显示「星球本体」 |
| `docs/screenshots/r66-globe-mobile.png` | 500×900 同一页面：星球占据上半屏，操作栏单行横滚，详情卡贴底 |
| `tests/test_r66_globe_lod.py` | 6 条字符串断言，锁住三档 LOD、roughness 下限、大气参数、轨道相机、深链、760px 断点 |

## 一条操作教训

同一 `--screenshot` 路径反复写时，headless Chrome 有时静默不落盘（文件缺失或长度不变）。**每次换新 `--user-data-dir` + 新文件名**才可靠；查不到文件时先怀疑落盘，不要怀疑页面。

## 仍然是缺口（下一轮候选）

1. 轨道档的星球没有「昼夜线」—— 光照方向固定，看不到夜面城市灯（`lights_2048.jpg` 已就位未用）。
2. `globe` 档的星球之间没有尺度参照（没有行星轨道线、没有比例尺），"1.6 万 km" 只能靠读数字。
3. 物理内核（R65）还没接进 `world3d` 的载具，行星重力/大气密度目前只在演示面板里跑。
4. 跨节点链交换协议（星球与星球之间"见到才存在"）只有本地的建链/撤链，没有跨节点握手。
5. 每个意识体对外只暴露 `/api/entity/*`，没有 `engine_url` 契约（"每个 3D 人/车/花/鸟都是一个引擎"还没落到接口层）。
