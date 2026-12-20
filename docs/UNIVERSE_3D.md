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
