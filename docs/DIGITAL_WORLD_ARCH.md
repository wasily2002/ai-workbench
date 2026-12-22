# 数字世界架构（工作台 → 宇宙 → 世界）

本文回答一个问题：**「工作台 = 真实世界数字世界入口」这句话，在这套代码里到底由哪几块拼成，哪块已经通了、哪块还缺。**
所有「已实现」项都能在仓库里指到函数；「计划」项明确标了落点，不做无依据承诺。

---

## 0. 三层结构

| 层 | 载体 | 当前状态 |
| --- | --- | --- |
| 工作台（外壳） | `web/` + `app/main.py`（FastAPI，8010） | 已运行：世界/星体/碎片元数据、链上快照、高程场瓦片、`/hud` 与 `/static` 静态页 |
| 宇宙（轨道层） | `hud/universe3d.html` 的星图 / 观测档位 | 已运行：星体类型程序化生成、链上快照→引擎实时三级档位、宇航器四型号 |
| 世界（地表层） | 同文件 `surface` 子系统 | 已运行：Google Earth 式连续下潜 → 城市街区 → 街道/车流/行人/信号灯 |

一个文件装下三层是**刻意**的：单文件 = 单次下载、单次授予的 token、没有跨文件状态不一致。等拆包收益大于成本时再拆。

---

## 1. 三个空间尺度，各自的落地手段

用户给的三尺度（微观 / 中观 / 宏观）不是三种场景，而是**同一个坐标系下的三种精度**。当前实现按「米」为唯一真单位打通：

| 尺度 | 量级 | 现在有什么 | 缺什么 |
| --- | --- | --- | --- |
| 宏观 | 10³–10⁷ m | 星球半径可配（2100 / 6371 km）、真实经纬锚点 `earthAnchor`/`geoToLocal`、引擎高程场瓦片（`/api/worlds/{id}/heightfield`，257×257、缓存到 `~/.ai-workbench/heightcache`）、**卫星城区流式加载**（R19：任意经纬落地即长出一座 340 m 半径的街区，走远整组卸载）、**按预算选档 + 运行期降载**（R21：成本口径 → 14 ms 预算 → 中位帧时调度，清晰度随算力退让） | 卫星城还没有信号灯与过街行人；城外仍是程序地形，不是真实地表影像；成本口径是估算表，尚未用 `renderer.info` 逐项校准 |
| 中观 | 10⁰–10² m | 街区/街道按 `CITY_ROAD_STEP = 120 m` 网格生成；**房间级**已有 BSP 平面图 + 0.25 m 行走网格 + A*（R25，`/api/indoor`、`/hud/indoor.html`）；载具是米级真实尺寸 | 室内只有 2D 顶视、无声学与家具体积、无场景理解（语义标签）；卫星城的楼还不能"点进去" |
| 微观 | 10⁻³–10⁰ m | **六轴臂 + 逆解 + 厘米级抓放**（R26，`/api/micro`、`/hud/micro.html`）：FK/多起点 DLS IK、五段抓放、桌面与障碍碰撞、抓取误差 5 mm 判定；plan_digest 可给别的节点复算 | 无力矩摩擦、无动力学时序、无视觉伺服（不可真机直接执行） |

**结论**：宏观通到任意经纬的街区，中观通到房间级导航，微观通到厘米级抓放；三尺度都有可复算的摘要（heightfield 参数 / plan_digest / plan_digest）。缺口集中在「三尺度之间的接缝」：卫星城的楼点不进室内、室内物体进不了机械臂的世界、机械臂动作没有被回放系统记录。R27 补的是另一条正交能力——工作台能改本机文件（世界描述、场景配置、代码都是文件，改文件就是改世界），并且改动有备份与审计，可以被链上节点复核。

---

## 2. 命名空间 = 空间 × 时间（把笔记形式化）

笔记里三条其实是一个式子的三个读法：

```
看见(ns, 观察者, t) = 观察者空间体积 ∩ 实体空间体积 ≠ ∅  且  实体在 t 时刻存在
```

- **空间**：`visStats()` 用 `THREE.Frustum`（由相机 `projectionMatrix × matrixWorldInverse` 构造）对楼/车/人的包围球做 `intersectsSphere`，并按档位折算可视距离。实测同一场景朝城市 `529` 栋 / 背对 `115` 栋，判定有效。
- **时间**：`recordHistory`（0.2 s / 帧，400 帧 = 80 s）→ `replayStep`（按 `t0 − offset` 回退找帧，`applyHistory` 只重写实例矩阵不碰仿真）→ 第一人称 / 第三人称回放。「限时展示」= 只渲染 `|t_now − t_entity| < window` 的实体。
- **命名空间 key**：建议统一成 `ns://world/{world_id}/frame/{frame_id}`，空间轴是 `world_id`（一个星球/引擎），时间轴是 `frame_id`（一次快照）。现在的入参已经是这个形状：`/api/worlds/{id}/heightfield?span&res&cx&cz&seed` 是空间寻址，链上快照 `chainRecord()`（迁移 067 落库）是时间寻址。

**为什么这条重要**：一旦空间与时间都变成寻址参数，「不同命名空间」就不是抽象概念，而是**同一条 URL 的两个坐标**——跨工作台互访（下一节）就是交换 URL。

---

## 3. 算力：档位是客户端承诺，贡献是链上撮合

- **档位**（`SURFACE_TIERS`）：`low / mid / high` 三档，每档给出角向/径向段数、贴图边长、楼/树/蔓延数量、是否水面阴影、`draw` 视距、雾距。设备的 `high` 与目标档位解耦（`设备 high 档` 只表示能力）。
- **摩擦点**：现在档位由客户端选，服务端不参与。要做「算力不足自动降档 / 富余才升档」，得让引擎报一个**每瓦片成本估计**，客户端据此选档——这条还没做。
- **闲置算力贡献（类 CDN、不发币）**：形态是「请求方把一帧/一块瓦片的渲染或高程计算外包给其他工作台，拿回带签名的结果」。落点建议：
  - 任务单：`POST /api/compute/jobs`（瓦片 key + 分辨率 + 截止时间）；
  - 结果：`POST /api/compute/jobs/{id}/result`（携带 `world_id`、`frame_id`、瓦片坐标、结果哈希）；
  - 校验：请求方本地重算抽样瓦片比对哈希（抽样率按奖励权重递增），不通过则丢弃并降权；
  - 奖励：走**工作台积分**（已有的积分条/签到入口），不引入代币。
  现有代码里最接近的雏形是 heightfield 的 `~/.ai-workbench/heightcache/<sha1>.bin` 内容寻址缓存——把「本地命中」换成「向别的节点要同一 sha1」，链路就通了。

---

## 4. 外界访问与「每个数据集独立」

- 现在工作台是**单机服务**：`8010` 上的 FastAPI，静态 `/hud`、`/static`，接口 `/api/worlds*`、`/heightfield`、链上快照。认证是短时 token（`mint_token.py` 签发，10–20 分钟过期）。
- 要让外界（链上服务商 / 其他工作台）访问，缺的是：**调用方身份**（签名而非 token）、**配额与限流**（按瓦片/帧计次）、**结果可验证**（3 节里的哈希）。这三样齐了，「服务商提供算力带宽」才不是一句愿景。
- 「每个数据集都是一个独立的命名空间」在当前实现里就是 `world_id` 隔离：一个 world 有自己的 seed、半径、锚点、城市尺度，互不干扰。真正的多数据集互操作（跨 world 引用同一个实体）需要全局实体 ID，现在没有。

---

## 5. 工作台编辑本机全部文件

Agent 侧能力已经具备（读写/编辑/搜索本机任意授权路径）。缺的是**把它暴露成工作台 UI**：文件树 + 编辑器 + 保存回写。落点：`web/` 里加一页 `files`，后端走已授权的项目目录，不做越权浏览。

---

## 6. 自我进化：用本机已下载的大模型做微调

可执行的最小闭环，全部复用已有产物：

1. **数据**：每次任务的 `trajectory.jsonl`（工具调用 + 结果 + 成败）就是天然轨迹数据集；`docs/` 里的每轮验收记录是标注。
2. **筛选**：只留「自检通过」的轨迹（本轮已有的事实：全量测试 192 passed、无头 Chrome 截图验收）。
3. **微调**：本机模型走 LoRA，输入是「用户诉求 + 当前代码状态」，输出是「下一步动作 + 校验脚本」。
4. **评估**：用本轮的**确定性回放**机制做基准——固定 seed + 固定帧序列，比对 `visStats`/`historyInfo`/`traffic` 这些数值指标，判断微调后是否退化。这也是「回放」除验收之外的第二个用途。

---

## 7. 路线（按依赖排序，不按愿望排序）

| # | 事 | 依赖 | 状态 |
| --- | --- | --- | --- |
| R18 | 命名空间 = 空间 × 时间：可见性统计 + 时间轴回放（第一/三人称） | — | **已完成** |
| R19 | 城市从「圆心圆盘」改为「以落点为中心的分块流式生成」 | 高程场瓦片链路 | **已完成**（卫星城区：480 m 吸附格 + 340 m 半径 + 2.6 km 卸载；缺口：卫星城无车流/行人） |
| R20 | 车流/行人从「全局数组」改成「按地块分组调度」，卫星城也有交通 | R19 | **已完成**（每块地自带 traffic/peds，坐标沿用世界系；卫星城行人沿人行道往返、不在无灯路口横穿） |
| R21 | 每瓦片成本估计 → 客户端自动选档（算力不足降档） | R19 | **已完成**（`COST_UNIT` 估三角形/纹理/绘制调用；`costModel()` 用实测吞吐反推各档毫秒；`pickStartTier()` 进地表前按 14 ms 预算选档；`stepLoadGovernor()` 墙钟 1.5 s 窗口、中位帧时判 fps，`fps<40` 降级 / `fps>55` 三级回升，降载同时降像素比（1 / 0.85 / 0.7）；软件光栅器自动判 low。遗留：建城长帧是加载尖峰而非稳态低性能，下一步做增量建城） |
| R22 | 计算外包任务单 + 结果签名 + 抽样校验 + 积分奖励 | R21 | **已完成**（见 `docs/COMPUTE_OUTSOURCE.md`：spec 规范化→摘要→ed25519 签名→确定性抽样重算→积分账本；任务板/领单/提交/排行 8 个端点；`scripts/compute_node.py` 本机即志愿节点；实测作弊节点「摘要自洽但改了一个采样点」被重算当场驳回。缺口：只外包 heightfield，带宽未外包，积分只入不出） |
| R23 | AI 副驾：豆包式对话 + 真工具调用 + 本机 GGUF 模型 | 已有 API | **已完成**（见 `docs/AI_COPILOT.md`：`/hud/copilot.html` 会话列表+消息流+内联工具卡+深度思考开关；8 个技能全部落库为动作（查库/检索/经纬定位/发布任务单）；`plan()` 规则式规划；`ai_local.py` 懒加载 `qwen2.5-1.5b-q4_k_m` 改写回答，无模型则降级为技能模板。缺口：不流式、无多步计划、副作用无二次确认） |
| R24 | 副驾补齐：SSE 流式 + 写库二次确认 + 依赖入库 | R23 | **已完成**（`/api/ai/sessions/{id}/stream` 五事件 plan/tool/delta/pending/done；`confirm_token`=sha256(会话+计划)[:16]，确认请求沿用最后一条用户消息不重复落库；页面 fetch+ReadableStream 自切 SSE，贴底才自动滚屏；`requirements.txt` 补 llama-cpp-python/diskcache。测试 +5，全量 210 passed） |
| R25 | 室内/中观：房间几何 + 导航图 | R19 | **已完成**（`docs/INDOOR.md`：BSP 平面图（门洞必连通 + 全楼共用楼梯井）、0.25 m 行走网格、8 邻接 A*（禁切墙角、竖向只走楼梯、起点吸附）、路径拉直；`/api/indoor/*` 5 端点 + `hud/indoor.html` 2D 顶视；副驾 +2 技能 `room.list`/`room.route`。测试 +8，全量 218 passed。缺口：只有 2D、无语义、无动态障碍、卫星城的楼还点不进去） |
| R26 | 微观：刚体物理 + 抓取约束（厘米级） | R25 | **已完成**（`docs/MICRO.md`：六轴 FK、多起点 DLS 逆解（36 个网格目标最差 <1 mm）、五段抓放（抓取误差 >5 mm 判抓空）、桌面/障碍 2 cm 采样碰撞、段间轨迹校验；`/api/micro/*` 5 端点 + `hud/micro.html` 等距投影（前端指尖与后端 fk 差 0.2 mm）；副驾 +1 技能 `arm.pick`。测试 +9，全量 227 passed。缺口：无力矩/摩擦、无动力学时序、无视觉伺服） |
| R27 | 工作台文件编辑 UI | 已有 agent 文件能力 | **已完成**（`docs/FILE_EDIT.md`：`/api/fs/*` 7 端点（roots/list/read/write/mkdir/history），根目录白名单 + resolve 后必须落在根内（拦 `..`/软链/根外绝对路径）、覆盖前备份到 `~/.ai-workbench/filebackup/`、`file_edits` 审计（改前改后摘要与字节）、`expect_digest` 不符 → 409 不覆盖、二进制 415、512 KB 上限只读；`hud/files.html` 目录树 + 编辑器 + Ctrl+S + 历史；副驾 +2 技能 `file.read`/`file.write`（后者需确认）。测试 +9，全量 236 passed。缺口：无删除/改名/移动（刻意）、无目录级锁与冲突合并、无语法高亮与 diff） |
| R28 | 样本 → 路由学习 → 固定基准（微调的数据面） | R23 副驾、R24 轨迹 | **已完成**（`docs/EVOLVE.md`：`evolve_samples` 采集每次工具调用、`learned_routes` 收敛路由（规范化键 + 字符二元组 max(cos,dice)）、三级覆盖策略（无解 0.45 / 有解 0.90 / 带槽位 0.65）、12 例基准训练与验收分离，规则 4/12 → 规则+学到 7/12（+3）、`evolve_runs` 每次落库、`/api/evolve/learning-set` 导出 SFT JSONL 给将来的 LoRA；`hud/evolve.html`。测试 +8，全量 244 passed。缺口：字符相似度不懂语义省略，5 例仍错；本机无 torch/peft，权重训练未做） |
| R29 | 换表征：本机 GGUF 句向量 → 混合路由 | R28 | **已完成**（`docs/EVOLVE.md` §9：`ai_local._Embedder`（embedding+mean pooling，1536 维，单句 ~440 ms，独立实例不抢对话上下文）、`route_vectors` 表与 learn 时作废、`hybrid_match` 0.55 向量 + 0.45 字面、阈值另立 0.60/0.82；基准 4/12 → 7/12 → **8/12**；否定结论已记：向量单用 6/12、last-token pooling 1/12。测试 +6，全量 250 passed。缺口：阈值未按工具标定，3 例卡在 0.55–0.61） |

**边界（现在明确不做）**：不发币；不做跨工作台的实时同场景联机（只做瓦片/帧级外包）；不在没有物理求解器的前提下声称「真实碰撞」（当前车与人是规则驱动的运动学，碰撞只体现在「让行/停线」这类判定上）。
| R30 | 阈值标定 + 来源标签 + 干净评测 | R29 | **已完成**（`docs/EVOLVE.md` §10：`075_evolve_calib.sql` 按工具 floor+margin、`076_route_source.sql` 路由标 run/seed/demo、`ROUTE_BANK` 26 条出厂短语 + `seed_bank()` 幂等、`vector_index(strict=True)` 干净索引、基准扩到 20 例并分 dev/test。实测 规则 8 → 字面 11 → 向量 14 → 标定 11 → 干净 12；两个否定结论（标定亏了、1.5B 重排亏了）已写入文档。测试 +7，全量 257 passed） |
| R31 | 缺口清单驱动的覆盖度进化 | R30 | **已完成**（`docs/EVOLVE.md` §11：`077_evolve_gaps.sql` + `record_miss/gaps/expand/expand_gap`，副驾空规划自动记缺口；few-shot 提示 + 答案腔过滤 + 一次重试；验收协议 dev 教 / test 考：干净索引 12→**15/20**（dev 4→7、test 8→8 不动），向量混合 14→17。已知缺口：参数型技能（arm.pick / world.locate）不能纯文本扩写。测试 +9，全量 266 passed） |
| R32 | 参数型技能的槽位化扩写 | R31 | **已完成**（`docs/EVOLVE.md` §12：`slotify/expand_slot` 把坐标与路径抠成 `@` 占位，模型只改说法、不改数字，`_repair_slot` 救回丢 `@`/抄回数字两种手滑，按 0.6/0.8/0.95 三轮合并凑条数；扩出的说法与同一组 args 一起入库，`plan_any` 命中即带参数执行。干净索引 15→**17/20**（dev 9 / test 8 不动）。测试 +2，全量 276 passed） |
| R33 | 缺口分级 + 扩写自检（两个闸门） | R32 | **已完成**（`docs/EVOLVE.md` §13：`triage_text` 用字面分 + `TOOL_HINTS` 词表偏置判「该问人 / 该扩写」，ask 的缺口把候选技能摆出来点选（`/gaps/{id}/triage`、`/gaps/{id}/assign`）；`selfcheck` 逐条判「是不是最像自己的技能」，跨技能的一律拒并写明「更像谁」；`_lex` 剔数字避免坐标噪声。顺手修 `rebuild_routes` 把 expand 误标成 seed 的来源错误。规划器未改，20 例基准与 R32 一致（干净 17/20，dev 9 / test 8）；测试 +12，全量 288 passed） |
| R34 | 分级回填 + 词表自动生长 | R33 | **已完成**（`docs/EVOLVE.md` §14：`assign_gap(..., learn=True)` 把用户点选的那句话立刻 `slotify` 取参 → `capture(source="assign")` → `rebuild_routes()`，参数型句子连坐标一起留下，`learn=False` 可只钉不学；`learn_hints` 从路由库按工具统计「只在这个技能出现」的字与二元组写 `evolve_hints`（迁移 079），`_hint_bonus` = 静态 + 学到词封顶 0.30；`triage_eval` 把口径改成 给对 / 给错 / 老实问人（ask 不算失败）。实测学出 107 个独有词，分级 17 right / 2 wrong / 1 ask（dev 9-1-0 · test 8-1-1），规划器未动（干净 17/20，摘要 ab89e14fe1bfa077）；顺手修 `learn_hints` 缓存失效写成局部变量的 bug。测试 +9，全量 297 passed） |
| R35 | 外壳巡检与修复（统一导航 / 控制台可用 / favicon） | R34 | **已完成**（`docs/HUD_SHELL.md`：自建无头 Chrome 巡检 14 个 HUD 页面，抓异常/console error/HTTP≥400/结构；修掉四件事——① 14 页各写一条 `<nav>`、链接数 1→10 不等且高亮样式三种，改成 `hud/nav.js` 单源导航（全屏页下移贴顶层、满高页让出 44 px）；② `hud/app.js` 不读 URL 里的 `?token=` 且只发 `X-LAN-Token`，控制台审计日志一直 401，改为落 token + 双头发；③ `PC_CONTROL_ROOTS` 未配即整页未加载，改为默认只放开本仓库目录并新增 `GET /api/pc/roots` 在页面上写清根与白名单命令；④ 图书馆切换器把「我的图书馆」拼两遍，改 `worldLabel()` 带租户短号。复测 14 页零异常零失败请求；新增 `tests/test_hud_shell.py` 20 例，全量 317 passed） |
| R36 | 编辑器补齐：改名 / 移动 / 软删 / 撤销 / 按名找 / 写前 diff | R27、R35 巡检 | **已完成**（`docs/FILE_EDIT.md` §9：`fs_edit` 新增 `find/resolve_lenient/rename/move/delete/restore`，删除是移进 `~/.ai-workbench/filedelete/` 的软删且可 `restore`，每次动作都写 `file_edits`；`resolve_lenient` 让「读一下 README.md」「写进 notes.md」这种裸文件名可执行——相对路径写错先按尾巴匹配再退化成按名找，同名多处按「近 / 浅 / 新」排序、打平才报 `ambiguous`，同时收敛嵌套授权根避免同一文件数两遍；`hud/files.html` 保存改两段（`showDiff` 逐行 +/− 与 `+n/−n` → `确认写入`）、删除后可点状态行撤销、左栏「按文件名找」结果两行式带相对路径、未打开文件时重命名/删除禁用。测试 +11（`tests/test_fs_ops.py`），全量 **328 passed**。缺口：无语法高亮、无三向合并、`find` 仍是全根 walk 未建索引、回收站无保留期） |
| R37 | 副驾升级为可长期用的 AI 对话工作台 | R23、R24、R36 | **已完成**（`docs/AI_COPILOT.md` §10：页面自写 Markdown 渲染（标题/粗斜/行内码/围栏代码块带语言与复制/列表/引用/分割线/链接，先转义）、`AbortController` 停止生成并保留已生成部分、`重新生成` 走 `stream{regen:true}`（不新增用户消息、删掉上一版答案）、会话改名/删除/按标题与正文搜索（`PATCH`/`DELETE`/`GET ?q=`）、`localStorage` 记住上次会话、空态四张建议卡、输入框自动长高 + 输入法回车保护、≤860 px 侧栏抽屉、消息级与代码块级复制；后端新增 `rename_session`/`delete_session`/`drop_last_assistant`。测试 +7（`tests/test_ai_sessions.py`，含页面能力断言），全量 **335 passed**。缺口：附件/图片输入、消息编辑重发、多模型切换、点赞点踩回流、会话置顶分组、长会话虚拟化） |
| R38 | 对话层补齐：附件、改问重发、点赞点踩、置顶 | R37 | **已完成**（`docs/AI_COPILOT.md` §11：`POST /api/ai/upload` 落 `~/.ai-workbench/ai_uploads/<会话>/`（10 MB，413/400）、`plan_any` 自动把消息里的 `ai_uploads` 路径转成 `file.read` 并丢掉 `files.search`、`fs_edit.roots()` 收编附件目录；用户消息可「编辑并重发」（`truncate{after_id}` 清该轮及之后）、助手消息 👍/👎 落 `ai_messages.feedback`（迁移 080）、会话 `pinned` 置顶；标题只取首行并剥掉附件清单，用户气泡把附件渲染成芯片。测试 +7（`tests/test_ai_chat_r38.py`），全量 **342 passed**。缺口：图片/PDF 视觉理解、附件清理策略、反馈未真正回流微调、多模型切换） |
| R39 | 附件真正读得动：PDF/docx 文本层 + 换模型不改环境变量 | R38 | **已完成**（`docs/AI_COPILOT.md` §12：新建 `app/doc_read.py`（PyMuPDF 逐页抽文本，40 页 / 6 万字上限；docx 走 zipfile 抽 `<w:t>`；每页不足 20 字判扫描件并明说需要 OCR；损坏/加密报 `bad_pdf`、缺引擎报 `no_pdf_engine`）；`_attachment_calls` 按扩展名分流 `doc.read` 并把 `workspace.overview` 一起丢掉；回答只给读到什么、路径进卡片、显示名剥掉上传时间戳；`ai_local` 加 `_PREFERRED/list_models/use_model`（`vision` 标出 moondream 主干、切换不预加载）+ `GET /api/ai/models`、`POST /api/ai/models/use`；页面模型徽章可点出弹层、工具卡默认展开最后一张、有卡片不再重复渲染纯文本、`clean_title` 剥附件块并清洗 5 条历史脏标题。测试 +6（`tests/test_doc_read.py`），全量 **348 passed**。缺口：图片/扫描件 OCR（moondream 单图 ~60 s、中文差，暂不做）、表格版面、会话级模型）|
| R40 | 扫描件/图片 OCR（RapidOCR）+ 👍👎 真回流 | R39 | **已完成**（`docs/AI_COPILOT.md` §13、`docs/EVOLVE.md` §15：① `doc_read` 增加 OCR 分支——扫描件 PDF 逐页 150 dpi 渲染后 RapidOCR，图片直读，最多 5 页并明写截断；实测冷启动 51.7 s、预热后 4.6 s/页，`main.py` lifespan 加后台预热线程（`OCR_WARMUP=0` 可关）；选型结论落文档（moondream 60 s/中文差、pytesseract 缺 tesseract 二进制，均弃用）。② `set_feedback(..., learn=True)` 把人工判断回流进化层：👍 记 `source=feedback` 成功样本（已存在则升级来源）并 `rebuild_routes()`，👎 记负样本、无规划时补缺口，取消不学，重复点赞幂等；页面给 toast 提示。测试 +15（`test_doc_read.py` 9 例、`test_ai_feedback_learn.py` 6 例），全量 **357 passed**。缺口：表格结构、>5 页续读、负样本尚未参与降权、反馈改不了措辞）|
| R41 | 宏观→中观打通 | `app/geo.py`（米制↔经纬可逆换算）、迁移 081、`indoor.plan_for_building`(seed 由世界+楼派生) + `KIND_FOOTPRINT`、`POST /api/indoor/from_world`、`GET /api/indoor/nearest`、`hud/universe3d.html` 射线选楼（surface.camera + AABB，≤120 m，E 键/进楼按钮）、`hud/indoor.html` 面包屑 + `?world&bid&x&z` 深链、回星图经纬深链 |
| R42 | 垂直动线 + 世界锚点 | R41 | **已完成**（`docs/INDOOR.md` §8：`plan.entry`（主厅南墙 1 m 门洞，门内退一格起点）、`plan.lift`（贯通各层电梯厅，单层为 null）；`route` 支持 `{"entry": true}`；迁移后旧场景按**自身 seed/尺寸/层数**补生成 entry（修掉「默认 footprint 覆盖旧楼」的真 bug）；`set_planet` 可写 `lat/lon/anchor_name`；新建 `app/bldg.py` 让 HTTP 与副驾共用同一条进楼路径；副驾 `bldg.enter` 技能 + `rules:strong` 直通；`indoor.html` 表单跟 plan 同步、星图来的楼只读、入口标注收进画布；副驾有卡片的工具卡默认展开、卡内链接可点。测试 +12（`tests/test_r42_vertical.py`），全量 **378 passed**） |
| R43 | 中观→微观打通（工位） | R26、R41–R42 | **已完成**（`docs/MICRO.md` §9：迁移 082 `micro_benches`（`(scene_id,room)` 唯一）+ `micro_tasks.bench_id`；`POST/GET /api/micro/benches`、`GET /api/micro/benches/{id}`；`/pick` 收 `bench_id`；室内页房间行「工位」按钮 → 幂等钉 + 跳 `/hud/micro.html?bench=`；微网页面包屑 `宏观→世界→楼→F→房间→经纬` + 回室内深链 + `工位 #id` 徽章，抓放自动带 `bench_id`；修 micro 页高度溢出；副驾 `bench.pin` 技能与强意图直通。测试 +6（`tests/test_r43_bench.py`），全量 **384 passed**；三尺度首次连成一条可点通的路） |
| R44 | 视野边界与手机端 | R41–R43 | **已完成**（`docs/INDOOR.md` §9：`list_scenes` 每行加 `dist_m/bearing_text/in_view`，顶层 `in_view_m=2000`，卫星城被卸载后仍能标「· 视野外」；室内侧栏「最近进过的楼」换楼器（同一栋楼反复命中所以行尾带 `#id`）；≤860 px 转纵向、侧栏变顶部抽屉、面包屑单行横滑；根因是 4 个 hud 页缺 `<meta name="viewport">`，手机按 980 px 虚拟宽渲染导致媒体查询全部失效，补上后 `innerWidth=390`。测试 +3（`tests/test_r44_scene_list.py`），全量 **387 passed**） |
| R45 | 负样本降权 + 窄屏收尾 | R28–R34、R44 | **已完成**（`docs/EVOLVE.md` §16：👎 从统计数字变成真实扣分——`pen = 0.35 × max(cos,dice)`，相似度 ≥0.45 才扣，只扣被点名的工具，纯字面不占嵌入；`negative_index()` 按 `(总数,max_id)` 缓存，新踩立刻生效；`stats` 暴露 `negatives/neg_tools/neg_max`，进化页写明；基准仍 clean 18/20 未被拖累。`files.html`/`evolve.html` 真窄屏：目录变抽屉、编辑器吃满、表格横滑。测试 +4（`tests/test_r45_negatives.py`），全量 **391 passed**） |
| R46 | 负样本分档 + 扫描件继续读 | R45、R40 | **已完成**（`docs/EVOLVE.md` §17：人工踩 1.0 / 动作失败 0.55 分档；人工踩再叠一层句向量余弦，预算 40 条、阈值 0.86（1.5B 当向量用，0.62 会误伤无关短句）、查询向量按句缓存；`docs/AI_COPILOT.md`：`doc_read.extract(ocr_from, ocr_pages)` 返回 `next_page`，`doc.resume` 技能 + 「继续读」规划，副驾页 `?session=` 深链。测试 +6（`tests/test_r46_paging.py`），全量 **397 passed**） |
| R47 | 上车入口可见化：地表 HUD 四个可点动作 + `?drive=1` 直接上车 + 驾驶舱首屏入口卡 | `hud/universe3d.html`、`hud/index.html` | `tests/test_r47_drive_entry.py`(5) |
| R48 | 星球外观换成真实卫星影像（漫反射+法线+云层+夜景），远景链上快照同源 | `hud/universe3d.html`、`hud/tex/*` | `tests/test_r48_earth_textures.py`(3) |
| R49 | 由远及近看地球：起始高度按角直径反推、几何级数下降、球体同源真图+锚点对齐、太空无雾无穹顶 | `hud/universe3d.html` | `tests/test_r49_zoom_to_surface.py`(5) |
| R50 | 场景主题：预设 / 贴图生成 / 一句话 AI 完善，按世界持久化，天空地形雾楼云全吃主题 | `app/scene_theme.py`、`app/scene_theme_api.py`、`hud/universe3d.html`、`app/migrations/083_scene_themes.sql` | `tests/test_r50_scene_theme.py`(7)、`tests/test_r50_scene_ui.py`(5) |
