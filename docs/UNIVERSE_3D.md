# 宇宙 3D 场景（星图）· 行星外观说明

页面：`/hud/universe3d.html`（内联脚本，无外部依赖，`three.min.js` 走 `/static/vendor/three.min.js`）
截图：`docs/screenshots/universe3d-earth.png`、`universe3d-overview.png`、`universe3d-gas-ring.png`

## 2026-12-20 改造：从「发光球」到「真实星球」

旧实现：纯色 `MeshStandardMaterial` + 自发光 + 彩色 halo sprite + 彩色轨道环 + 1.4Hz 呼吸缩放。
问题：星球像塑料灯球，光照没有方向，星空蓝得发假。

新实现（全部离线程序化生成，不依赖任何网络贴图）：

| 项 | 做法 |
| --- | --- |
| 行星表面 | Canvas 噪声贴图，1024 级球面采样（512×256），3D value-noise + fBm 5 倍频，按类型做高程到颜色的映射 |
| 地形起伏 | 同一高度图同时作为 `bumpMap` 与 `roughnessMap`：海洋/低地更亮（太阳有反射），陆地/山地漫反射 |
| 云层 | 独立半透明球 `R*1.015`，云量来自另一套噪声，自转速度是地表 1.35 倍 |
| 大气 | `ShaderMaterial` 菲涅尔边缘光，`BackSide + AdditiveBlending`，只在向阳侧亮（`smoothstep(-0.35,0.55,dot(N,sun))`） |
| 气态行星环 | `RingGeometry` + 重写 UV（RingGeometry 默认 UV 会变放射条纹），环纹沿半径分布 |
| 自转 | 整星沿用倾斜轴（`group.rotation.z` ±0.21rad），地表缓慢自转，云层更快；**去掉了呼吸缩放** |
| 光照 | 单一太阳平行光 `0xfff4e2 / 2.1` + 极弱环境光 `0x2a3a55 / 0.55`，形成真实明暗终止线 |
| 星空 | 按色温分布的双层 Points（5200 暗星 size 10 + 420 亮星 size 26），0.5 比例压进银河带（倾角 0.42rad）；不再统一偏蓝 |
| 星云 | 三个 AdditiveBlending 大 sprite，透明度从 ×3.2 降到 ×1.5 |
| 轨道参考线 | 粗彩色环改为 `0x24385c / 0.35` 的细环，只保留导航语义 |

行星类型（按 `world_id` 哈希确定，稳定可复现）：

- `earth`：默认世界（`default_world_id`），海洋 + 大陆 + 极区冰盖 + 云层
- `ocean` / `ice`：公开世界
- `desert` / `volcanic` / `gas`：私有世界
- 标识色仍保留在 label 上（默认世界黄色 ★），星球本体不再用颜色区分可见性——可见性由环半径、体积和 label 表达

## 观测档位：链上快照 → 引擎实时（2026-12-20）

按「宇航器观测星球」的物理逻辑做三级距离档位：

| 档位 | 触发 | 画面 | 数据来源 |
| --- | --- | --- | --- |
| 链上快照 | 距离 > `R×19` | 一张平贴的方形「发布图」：球面正交投影烘焙的星体图像 + `⛓ CHAIN · #块高` 角标 | 链上元数据（`chainRecord()` 由 `world_id` 哈希派生块高/快照时间），不访问引擎 |
| 引擎实时 | 距离 < `R×14`（回退阈值 `R×19`，带迟滞） | 完整三维星球：贴图 + 云层 + 大气 + 行星环 + 自转与真实光照 | 引擎数据库（`/api/worlds`、world_id 真实数据） |
| 引擎离线 | 任意距离 | 永远停留在链上快照，顶栏徽标转红「引擎 · 离线」，目标详情写明「仅链上快照（引擎离线）」 | 仅区块链 |

细节：

- `probeEngine()` 用 3s 超时的 `fetch('/api/worlds?limit=1')` 判定引擎在线；离线时每 30s 重试一次，恢复后靠近即自动升级为实时渲染。
- 切换进入实时档位时给一次 `toast`/事件「已接入引擎数据库 · 名称」，回退不打扰。
- 链上快照是把等距柱状贴图做正交投影烘焙（256×256），再压暗去饱和，确保「看起来是图，不是渲染」。
- 调试：`__uni3d.engine()` 查在线状态，`__uni3d.lods()` 查每颗星当前档位，`__uni3d.forceEngine(false)` 模拟离线。

## 链上快照落库（迁移 067 + `app/chain_snapshots_api.py`）

前面那张「上链的图」不只是前端临时烘焙，服务端有对应记录，保证**可校验、可重放、离线可读**：

- 表 `chain_snapshots(world_id PK, block, sha256, snapshot_at, spec_json, published_by, created_at)`
- `spec` 是**确定性渲染描述符**：`{version, world_id, kind, seed, size, projection}`；客户端拿描述符重放即可得到同一张图
- `sha256` 是描述符规范化 JSON 的 SHA-256 —— 用于校验与缓存键（对描述符的摘要，不是对 PNG 字节的摘要）
- 发布时追加世界账本事件 `chain_snapshot_published`（块高、sha256、spec），与既有可验证账本串起来
- 读接口匿名可用；引擎彻底离线时前端按**同一套公式**本地派生，块高与在线时一致

确定性约定（前后端必须同步改）：

```
hash  = FNV-1a32("chain:" + world_id)
block = 1000000 + hash % 8999991
snapshot_at = 2026-12-20T00:00:00Z - (hash % 259200) 秒
kind  = 默认图书馆→earth；公开→[ocean,earth,ice][FNV1a(world_id)%3]；私有→[desert,ice,gas,volcanic][%4]
```

客户端优先采用**已发布**的 `spec.kind`（发布过的世界以链上为准），未发布才本地派生，避免两边类型打架。

验收：

```powershell
$h=@{Authorization="Bearer <token>"}
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8010/api/worlds/<wid>/chain_snapshot" -Headers $h
Invoke-RestMethod "http://127.0.0.1:8010/api/chain_snapshots?limit=500"
```

## 宇航器与真实物理（2026-12-20）

尺度约定（整个场景共用，前后端同源）：

| 量 | 约定 |
| --- | --- |
| 长度 | **1 场景单位 = 100 km**（`KM_PER_U = 100`） |
| 时间 | 压缩 **900×**（`TIME_SCALE = 900`，1 秒真实 ≈ 15 分钟仿真） |
| 速度显示 | `km/s = u/s × 100 / 900`；HUD 与目标距离一律用 km / 万 km |
| 加速度换算 | `a(u/s²) = a(m/s²) × 900² / 1e5 = a × 8.1` |

### 四种默认型号（可自定义）

| 型号 | 干质量 | 额定推力 | 加速度 | 结构极限 | 转向率 | 定位 |
| --- | --- | --- | --- | --- | --- | --- |
| 穿梭机 Pip | 3.2 t | 2.4 kN | 0.75 m/s²（6.1 u/s²） | 12 km/s | 1.5× | 极轻、灵巧，抗撞最差 |
| 侦察机 Kestrel | 9.5 t | 6.0 kN | 0.63 m/s²（5.1 u/s²） | 15 km/s | 1.15× | 快、加速猛，长途侦察 |
| 巡洋舰 Vector（默认） | 28 t | 11.2 kN | 0.40 m/s²（3.2 u/s²） | 11 km/s | 0.75× | 均衡 |
| 货运船 Mule | 62 t | 9.3 kN | 0.15 m/s²（1.2 u/s²） | 7 km/s | 0.42× | 重、慢，最抗撞 |

- 面板：动作条「宇航器 `P`」打开（居中弹层、**无滚动条**、Esc 关闭，打开时屏蔽 WASD 防止误开船）。
- 自定义：型号 + 载货滑杆（0–100%，总质量最多 ×1.6）+ 推进调校（50–160% 推力），存 `localStorage.wb_ship_profile`，改型号即刻重建网格（锥体/六棱柱/箱体三种外形 + 涂装）。
- 面板实时显示干质量、推力、加速度、结构极限、转向率，物理数值由 `thrust / mass` 推导，不写死手感。

### 物理改造（旧实现是伪造值）

| 项 | 旧 | 新 |
| --- | --- | --- |
| 平移 | `power=100/250` 直接加速度，`vx *= 0.995` 空气阻尼 | 牛顿式 `a = F/m` 积分，**太空无阻力**，松开推进保持惯性 |
| 限速 | 硬截断 `maxSp 290/500` | 「结构极限速度」= 型号参数，超出自动收油；加力 ×1.5 |
| 刹车 | `v *= 0.9` | 反推：沿速度反向施加 `1.3×` 推力，刹停即止 |
| 转向 | 按 `2.4 rad/s` 瞬时转 | 角加速度积分到 `turnMax`，有惯性与惯性滑行 |
| 碰撞 | 无（旧代码只对平面方块做过 `blockedAt`） | 球-球：星体 `R + 船长×0.45`、空间站 `r`；推出到表面、法向反弹系数 0.28、按法向速度平方扣船体 `min(95, (km/s)²×3.5×(70/hull))`，撞毁回港 |

HUD：坐标与距离换算成 km，速度显示 `km/s`，锁定条给出「距我（表面距）」。

### 星球尺寸由引擎提供者设置

- 数据源：`worlds.manifest_json → planet.radius_km`；`GET /api/worlds` 已回传派生字段 `radius_km` / `radius_source`。
- 缺省：私有 2100 km、公开 3000 km（正好等于现有 21 / 30 视觉半径，保持原有观感）。
- 设置入口：`POST /api/worlds/{id}/planet`（owner），写入 `manifest.planet` 并追加账本事件 `planet_configured`，`manifest_hash` 同步重算。
- **体积越大越吃算力**（`hud/universe3d.html` 里由半径推导，详情面板展示实际预算）：

| 量 | 公式（`R = radius_km / 100`） | 2100 km | 6371 km |
| --- | --- | --- | --- |
| 经向分段 | `clamp(24 + R×2.2, 24, 192)` | 70 | 164 |
| 纬向分段 | `clamp(segs×0.72, 16, 128)` | 50 | 118 |
| 三角面 | `segs × segsV × 2` | 7,000 | 38,704 |
| 贴图分辨率 | `clamp(256 + R×8, 256, 1024)` → 64 对齐 | 448×224 | 768×384 |
| 轨道间距 | `(420 + i%3×210) × max(1, R/21)` | 420 起 | ×3.03 外扩，避免大星体互穿 |

云层球分段随主球缩放，贴图仍走 `planetJobs` 队列（`planetTextures(kind, seed, res)`，缓存键含分辨率），大星体不会在首屏一次性阻塞。

验收：

```powershell
# 列表现已带半径
Invoke-RestMethod "http://127.0.0.1:8010/api/worlds?limit=5" | Select world_id,radius_km,radius_source
# owner 设置半径（6371 = 地球量级）
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8010/api/worlds/<wid>/planet" -Headers @{Authorization="Bearer <token>"} -ContentType 'application/json' -Body '{"radius_km":6371}'
```

无头验收：`__uni3d.shipStats()` 查当前型号推导值，`__uni3d.setShipPreset('hauler')` 切型号，`__uni3d.reload()` 重建宇宙（可在 `fetch` 上打补丁注入不同半径的世界做对比截图）。

## 地表模式：从轨道一路落到街道（2026-12-20）

从轨道「下潜着陆」进入，落点在第一人称城市街区（截图 `docs/screenshots/universe3d-surface-high.png`、`universe3d-surface-air.png`）。

### 下潜时间线（`surface.mode = 'descent'`，8.5 秒，真实时钟推进）

> 2026-12-20 第四轮改造为 **Google Earth 式连续下潜**：整段高度都有真几何地表，不再是「球贴图 → 突然换成街道」。新的分界见下表，旧版 45 km 以下的球模型已弃用。

| 高度（场景单位≈米） | 画面来源 | 说明 |
| --- | --- | --- |
| 588 km → 200 km | 星球真球（`globeGroup`） | 半径 = `radius_km × 1000` 米，轨道态的原样观感；大气壳只在 250 km 以上出现 |
| 200 km → 1000 km 半径圈 | **第三级地形 `huge`** | 极坐标网格 `draw → 1000 km`，径向按二次分布（内密外疏，高 40 环），顶点按 `-d²/2R` 真实曲率压弯 → 高空地平线的弧度是真曲率，不是贴图 |
| 200 km → 6 m | 本地地形 `local`（near + far + huge 三层） | 雾密度改为随高度衰减 `tier.fog / (1 + alt/2400)`：贴地是最厚的档位雾，45 km 处只剩 1/20，高空不会整屏刷白 |
| 8 km → 1.2 km | 云层掩护 `#surfVeil` | 上限 0.42 不透明度（旧版 0.92 导致整段下潜像糊了层白纸） |
| 落地 | `surface.mode = 'ground'` | 落点 (0, 96)，面朝 -Z 沿街，海拔 1.7 m |

地形真实感的三处关键改动：

- **山系两级**：25 km 尺度大山脉（±2.2 km）+ 5 km 尺度丘峰（±640 m）。旧版 520 m 振幅在 24 km 高空等于一张平地。
- **地表细节贴图**：`groundTexture()` 生成 256² 噪点（白底微色偏），以 64 m 一格铺在顶点色上（`map × vertexColor`），高空和近地都有颗粒感，不是塑料板；贴图按 seed 全局缓存，避免每次重建地表都重算 canvas。
- **远景平原压到山谷以下**（`cityY - 1400`）：它只是 1000 km 之外的兜底，否则平坦的它会盖住三级地形的山谷。
- **云层板改为 600 km × 12 次平铺**：24 km 高空俯视时看不到云板边界，云团直径约 10 km。

已知短板（下轮再修）：三级地形之间的角向密度差在低空仍能看到细网格纹；24–45 km 段的贴图 mipmap 偏高，远山对比度偏低。

### 郊区路网与蔓延（2026-12-20 第五轮）

高空俯视时城市不再是一块孤岛：

- **平原外扩到 7.2 km**：`terrainBase()` 的压平过渡改为 `(7200 - r) / (7200 - 1.6·cityR)`，城市坐在平原上、山从 7 km 外才起来。城市本来就该在平原上，这也给郊区和路网腾出平地。
- **`buildOuterRoads()`**：每 3 km 一条横/纵主干道（22 m 宽），铺到 ±12 km，顶点按 `terrainBase + 曲率 + 2 m` 逐 420 m 采样；只在地形起伏 < 55 m 的平原段铺，进山自动断开（稀疏网格上的山路会被吃掉）。
- **`buildSprawl()`**：沿主干道两侧成组开发，一个地块 2–5 栋灰块（26–80 m 见方、9–43 m 高），吸附到 3 km 路网，档位数量 low 0 / mid 240 / high 420 —— 近处看是一簇簇楼群，高处看是沿路展开的建成区。
- 地面云层板 600 km × 200 平铺（3 km 一格），云团直径 1–3 km，符合真实尺度；旧版 3 次平铺出来是 10 km 一团的巨型白斑。

已知短板：3 km 高度上郊区楼群仍是「灰块簇」，没有屋顶/立面细节；主干道颜色在草地上偏亮，需要压深；城市外围没有农田/林地分区。

### 下潜实测截图

`docs/screenshots/universe3d-descent-45km.png`（45 km，真曲率地平线 + 大气雾带）、`universe3d-descent-24km.png`（24 km 俯视，山体与云层）、`universe3d-descent-8km.png`（8 km，湖泊与丘陵）、`universe3d-drive-chase.png`（落地后追车视角，山体改动未破坏街道观感）。

### 地表档位（按算力分档渲染）

`resolveSurfaceTier()` 取「设备档 ∩ 星体算力档」的较低者：设备档看 `hardwareConcurrency / maxTextureSize / DPR`，星体档看 `radius_km`（≥2500 mid、≥5000 high）与 `load.tris`（≥20000 mid、≥40000 high）。

| 档 | 地形角向×径向 | 小区环数 | 贴图 | 建筑 | 树 | 停放车 | 车流 | 水面 | 阴影 | 雾 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| low（省电/集显） | 96 × 28 | 56 | 384 | 130 | 260 | 28 | 14 | 关 | 关 | 1/5200 |
| mid | 128 × 36 | 72 | 512 | 280 | 560 | 61 | 32 | 开 | 关 | 1/7600 |
| high | 160 × 44 | 92 | 1024 | 480 | 1100 | 105 | 54 | 开 | 1024 正交 ±260 | 1/9800 |

HUD 第三行写明当前档位、星体算力（面数）与设备档，用户能一眼看到「为什么画面是这样」。强制档位：`__uni3d.setSurfaceTier('high')`。

### 街区与交互

- 街道是**真几何**（三个 `InstancedMesh`：人行道 19 m / 路面 14 m / 中线 0.3 m），格网 `CITY_ROAD_STEP = 120 m`；楼体抖动上限预留 16 m 路肩，不会压到路面。路面比地形高 0.20–0.40 m 且彼此分层，避免 `near=0.3 / far=40000` 下的 z-fighting。
- 楼体是带窗贴图的箱体 + 独立屋顶薄板（否则仰视正常、俯视时屋顶全是窗户）；只有 high 档开阴影，且 `bias = -0.0006 / normalBias = 1.2`。
- 行走：WASD 4.2 m/s、Shift 9.2 m/s、空格跳（vy 5.4、重力 18）、圆-矩形推出式楼体碰撞、活动范围限制在 `cityR + 60`。
- 退出：`Esc` 释放指针锁、销毁地表场景（几何/贴图全 dispose），回到轨道视角。

### 调试句柄新增

`enterSurface(t)` / `exitSurface()` / `surface()`（含 `px/py/pz/grounded`）/ `setSurfaceTier(k)` / `freezeAlt(a)` / `view(pitch, yaw)` / `surfScene()`。
`freezeAlt` 冻结下潜高度用于截图，`freezeAlt(null)` 恢复。

## 载具：在街道上开车（2026-12-20）

落地后出生点右侧车道停着一辆车头朝 -Z 的车（1.9 × 0.68 × 4.4 m，真实尺寸），走到 9 m 内按 `F` 上车，再按 `F` 下车；`Esc` 在车上先下车、在地上才回轨道。

| 项目 | 数值 |
| --- | --- |
| 最高车速 | 30 m/s（108 km/h），Shift 加速到 44 m/s（158 km/h） |
| 加速度 / 刹车 | 8 m/s²（加速档 ×1.4）/ 14 m/s²·减速度 |
| 倒车 | 上限 -9 m/s，倒车时转向反向 |
| 阻力 | 风阻 `v·|v|·0.0016` + 滚阻 1.2 m/s²，松踏板再乘 0.5/s 衰减 |
| 转向 | 1.55 rad/s × clamp(|v|/6, 0, 1)，静止打方向不动 |
| 碰撞 | 圆-矩形推出（半径 1.1 m），撞楼速度乘以 -0.22 回弹 |
| 相机 | 追车第三人称，车后 8.6+0.14·v 米、车顶上方 3.3 m，FOV 64→77 随车速 |

上下车都会清空按键集合，避免带着油门下车或带着走路方向上车。

车流是独立的两条 `InstancedMesh`（车身 + 车顶共用同一批变换），每辆按 `{alongZ, road, lane, dir, t, v}` 沿道路格网循环，到 `±0.95·cityR` 绕回；数量随档位缩放（low 14 / mid 32 / high 54）。车流不参与碰撞，只做视觉密度，避免和玩家抢同一套 TTC 逻辑。

顺带修掉了 `buildCity` 里一个隐藏 bug：建筑实例化循环漏了 `bi++`，`inst.count` 一直是 0，所以以前的「街区」其实只有路和树，楼一栋都没画出来。现在按「每个街区 3×3 地块、每块最多一栋」排布，中心区楼更高（`dense` 权重），档位建筑数 low 130 / mid 280 / high 480，且不再重叠、不压路。

### 街道细节（2026-12-20 第二轮）

- **斑马线**：每个路口四个方向各 `4/5/6` 条（按 low/mid/high），条宽 0.55 m、长 3.4 m、间距 1.25 m，单个 `InstancedMesh` 承载全部条纹，高度 `cityY + 0.50` 压在中线之上。
- **红绿灯**：路口四角各一根 6 m 杆（`CylinderGeometry`）+ 一块 0.34×0.78 的实心亮块；灯头用 `MeshBasicMaterial` + `instanceColor`，所以不依赖光照、任何机位都看得见，绿 `#2fd08a` / 红 `#d8382f` 按路口奇偶交替。
- **商铺门脸**：每栋楼底部 3.8 m 一条门脸带（比楼体外扩 0.17 m），上方 0.46 m 招牌灯带（`MeshBasicMaterial` + 五色暖调 instanceColor），街道层的视觉密度不再只靠窗户贴图。
- **跟车**：车流按「同路同向」分组，组内按行进方向排序，车距 < 16 m 时把后车速度收敛到前车速度（`clamp(gap/16, 0.12, 1)`），不会再互相穿模。
- **撞车**：玩家车与车流做 2.9 m 圆-圆推出，撞击后速度乘 -0.25，不会直接开穿。
- **两处渲染修复**：东西向路面比南北向抬高 4 cm（路口两套平面必然重叠，不错层会出现黑带）；方向光 `sun.target` 跟随相机（否则阴影只覆盖原点 ±260 m，路口会出现一条硬边界黑带）。

### 视角与阴影（2026-12-20 第三轮）

- **两档视角**：`C` 在「第三人称追车」和「第一人称驾驶」之间切换。第一人称把相机放在风挡位置（`gy + 1.45`，车头前 0.75 m）并隐藏整车网格——没有座舱模型时，藏车比硬做内饰干净，也不会看到箱体内壁糊满屏幕。
- **环顾**：驾驶时鼠标只写 `surface.lookYaw`（限幅 ±1.15 rad），车头朝向始终由物理决定；松手按 2.4/s 自动回正。走路时才是直接改 `surface.yaw`。
- **掠射角阴影条纹修复**：沥青路面/人行道/中线都不再接阴影。24 m × 2400 m 的大平面在掠射角下自遮挡，会出一整片放射状条纹；同时 300 km 远景平原也不接阴影，`bias -0.0018 / normalBias 2.6`。
- **城区压平**：`terrainBase` 的平坦半径从 `0.72·cityR` 提到 `1.9·cityR`（到 `2.6·cityR` 完全过渡）。路面是浮点平面，地形只要在城区里起伏就会把远端路面吃掉。

## 性能

贴图不是加载时一次性生成，而是**按帧队列**（`planetJobs`，每 60ms 一颗）：首屏先出现基础色球体，随后逐颗细化，避免主线程长时间卡死。
单颗 512×256 贴图在无头 SwiftShader 下约 330ms，真实 GPU 机器更快。

## 调试句柄（`window.__uni3d`）

`targets()` 返回星球数组，其中 `planetKind` 为 `earth/ocean/ice/desert/volcanic/gas`，`clouds`/`ringMesh` 可直接检查。
另暴露 `planetTextures(kind, seed)`、`planetRing(R, seed)`、`atmosphereMesh(R, color)` 便于单独预览。

## 验收命令（无头 Chrome）

```powershell
# 服务需先起在 8010
node $env:TEMP\uni_shot2.mjs "http://127.0.0.1:8010/hud/universe3d.html?token=<token>" $env:TEMP\uni_diag.js $env:TEMP\uni_face.png
```

`uni_diag.js` 把飞船移到默认星球前方并摆正机位；脚本会打印 `EVAL:` 与页面 console 异常，异常为空才算通过。
