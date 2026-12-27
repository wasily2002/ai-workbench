# R146 / R147 报告：换开源工具链 + 真实物理参数体系

日期：2026-12-27　仓库：`D:\wasily-work\ai-workbench`

## 一、用户这一轮的两个硬要求

1. **「你就不能参考开源项目来实现么，这样子可以避免很多的坑」** —— 停止手写轮子。
2. **「系统中要可以实现真实世界所有的物理参数，例如重力加速度，摩擦力，引力等各种已知的参数」**。

第 1 条落在**取证工具链**上（最高频、最容易踩坑的地方）；第 2 条落在**常量表 + 接口 + 页面面板**上。

---

## 二、R146：取证工具链从手写 CDP 换成 Playwright

### 为什么换

旧脚本手写 CDP：headless 进地表后 1~3 s 必断（R139/R141/R142/R145 都是第 2~3 跑才成），
还要自己拼 `&_=时间戳` 绕缓存、自己 `browser.close()` 收僵尸进程。
这属于「用自研的东西复刻成熟库」的典型坑。

### 换了什么

| 旧 | 新（`scripts/wb_shot.py`） |
|---|---|
| 手写 websocket CDP | Playwright（复用本机 Chrome，不下载它自带的浏览器） |
| 手拼 `&_=时间戳` | `ctx.route` 强制 `Cache-Control: no-cache` |
| 手工收进程 | `browser.close()` 必回收，无 headless 僵尸 |
| `?land=1` 当落地 | 等 `targets>0` → `surface.active` 不为真就自己 enter 一次 → 再等 active（`ENTER_SURF_JS`） |

GL 参数固定 `--use-gl=angle --use-angle=d3d11 --enable-gpu-rasterization --ignore-gpu-blocklist`。

### 结果

- 冒烟 `r146-smoke` 首跑 17.6 s 一次通过（旧手写版平均 2~3 次）。
- `scripts/spirit_flow.py` 首跑 53.5 s，四阶段齐全。
- 不再需要「跑三遍捡成功那一次」。

---

## 三、R146：属性归属从「每件实体各自 grep」改成「先分句、再按最近占位」

### 真问题（不是调参）

旧做法：每件实体各自 `attrScope()` 把整段话 grep 一遍。同一句里一个「蓝」被楼查一次、车查一次，
**谁先查谁拿到**。所以「别人送我一辆蓝色的车，自己做一栋 40 米高的楼」经常把楼的颜色也判成蓝。

### 做法

1. 先用 jieba 写参照实现 `app/spirit_span.py`（`tokens/clauses/entities/cues/bind/analyze`），
   8 句 12 项基准上：原规则 **10/12**，新分配 **12/12**。
2. 在 `hud/universe3d.html` 落地 `spBindAttrs(text)`：三支（物品/楼/车）改为**消费分配结果**，
   一句里几件同类就产几件。
3. 线索按「离谁最近」**由近到远占位**：`cs.sort(by min dist)`，首选被占则退次选（`cands.slice(0,2)`）。
   否则「蓝」先占车、「红」更近再顶掉它，楼就没颜色。

### 两个坑（已记）

- `spBind` 这个名字**已被事件绑定函数 `spBind()` 占用**，函数声明提升把新函数覆盖，探针抓到
  `window.__spBind(...)` 返回 `undefined` → 改名 `spBindAttrs`，出口 `window.__spBind = spBindAttrs`。
- 评测必须**按类别配对**（页面输出顺序固定 item→bld→car，与语序无关），按下标比会把「顺序不同」误判成「属性错」。

### 结果

`scripts/spirit_span_eval.py`：同一批 8 句同时打页面 `__wbSpirit.parse` 与 `spirit_span.analyze`

```
OK  [rule] 1/1 占地 30 米，高 40 米的楼
OK  [rule] 1/1 一栋 30 米高的米白色楼
OK  [rule] 2/2 别人送我一辆蓝色的车，自己做一栋 40 米高的楼
OK  [rule] 2/2 盖一栋楼，高 60 米，蓝色，再给我一辆红色的车
OK  [rule] 1/1 来一个 1.5 米的球，天蓝色的
OK  [rule] 2/2 放一个灰色的箱子和一个绿色的柱子，都是别人送的
OK  [rule] 1/1 建一栋三层小楼
OK  [rule] 2/2 别人送我一辆蓝色的车，一栋楼
RULE 12/12  SPAN 12/12
```

### 顺带修掉的假阴性

`scripts/spirit_flow.py` 在多步场景会误报 `RESULT FLOW-PARTIAL`，原因不是产品 bug：
它只在 feed 里找楼的阶段词（选址/材料/施工/验收），而**物品的阶段词是 选位/备件/摆放/验收**、
车是 选位/备件/装配/验收（R141 的 `SP_STEP_ALIAS`）。改成从 `stg` 里解析「第 N 步 · 阶段：」
并按 `ALIAS` 映射回 0..3，判定「每一步是否四段齐全」。

修后复验「一个灰色的箱子和一个绿色的柱子，都是别人送的」：

```
steps: {1: [0, 1, 2, 3], 2: [0, 1, 2, 3]} four: True elapsed 29.7s
RESULT FLOW-OK
```

两件物品都真实落地（灰箱 x=6.4 / 绿柱 x=8.3，来路都 gift），四阶段齐全。

---

## 四、R147：真实物理参数体系

### 后端（已写完并验证）

- `app/physics_constants.py`
  - **基本常数**：SI 定义值（c、h、e、k_B、N_A）标 `exact: True`；CODATA 2018 实测值带 `rel` 相对不确定度。
  - **地球**：WGS84 椭球 + IGF80 纬度重力 + 自由空气高度改正。
  - **ISA 七层大气**：`isa_at(h)`，超 84.852 km **返回 None，不外推**。
  - **天体 15 个**：含用 `GM/R²` 复算的 `g_from_gm` 与表值对照、逃逸速度、平均密度。
  - **材料 13 种**（密度/比热/导热）、**接触 10 组**（μs/μk/恢复系数 e）、滚动阻力、折射率、水/空气物性。
  - **派生量**：`jump_height / terminal_velocity / sound_speed / scale_height / coriolis_param / shadow_length / synchronous_radius`。
- `app/physics_constants_api.py`（`prefix="/api/physics"`，由 `main.py` 的 `_autoload_routers()` 自动挂载）
  - `GET /constants`、`/constants/{group}`
  - `GET /celestial`、`/celestial/{name}`
  - `GET /atmosphere?h=`（超 ISA 顶返回 404，明确说「要用经验模型」）
  - `GET /derive?planet=&sun_alt=&h=&lat=`

火星实测（`/api/physics/derive?planet=mars`）：

```
g 3.721（GM/R² 复算 3.728）  逃逸 5.03 km/s  密度 3934 kg/m³
跳高 1.21 m  落 1 m 0.733 s  落 10 m 2.318 s  1.7 m 物影 2.03 m
声速 226.2 m/s  标高 10662 m  地表 ρ 0.0154 kg/m³  人的终端速度 237.6 m/s
```

### 前端（本轮新增）

抽屉里加「物理参数」面板（`#physTabs` / `#physList`），四个分页：

| 分页 | 内容 |
|---|---|
| 本星球 | 天体、重力 g、g（GM/R² 复算）、逃逸速度、平均密度、平均半径、自转周期、地表空气密度 |
| 派生量 | 跳高、落 1 m / 10 m 用时、1.7 m 物影、地表声速、标高、人的终端速度 +（地球）当前高度的 ISA 温度/气压/密度/声速 |
| 基本常数 | 22 条，SI 定义值带「· 定义值」标记 |
| 材料·接触 | 6 种材料密度 + 6 组接触的 μs/μk/e |

**页面里不出现任何写死的物理常量**：全部 `fetch('/api/physics/*')`。
当前星球键取自 `surface.phys.key`（R65/R67 的物理内核链路），所以落到哪颗星就显示哪颗星的值。

三条**如实拒绝编造**的口径：

1. 大气剖面只有地球有 ISA 七层。非地球显示「本星球无 ISA 分层，不套地球曲线」，只给后端算的 `rho_surface`。
2. 高度超 84.852 km 后端 404，前端显示「高于 ISA 顶，不外推」。
3. `planetKey` 与当前地表不是同一颗时，「地表空气密度」显示「—（不是当前地表）」，不拿当前地表的数冒充。

### 取证

`scripts/r147_phys.py`（Playwright）：

```
[tab] planet 本星球: 8 行        重力 g = 9.80665 m/s²   平均半径 6371.0088 km   自转 23.9345 h
[tab] derive 派生量: 12 行       跳高 = 0.46 m ...        该高度声速 = 340.25 m/s
[tab] fundamental 基本常数: 22 行
[tab] materials 材料·接触: 12 行
[mars] planet: 8 行              重力 g = 3.721 m/s²     地表空气密度 —（不是当前地表）
[mars] derive: 10 行             跳高 = 1.21 m            地表空气密度 0.015375 kg/m³
RESULT PHYS-PANEL-OK
```

同一套渲染、只换天体键，地球 0.46 m / 火星 1.21 m —— 证明数值不是写死的。

截图（`docs/screenshots/`）：
`r147-phys-planet.png`、`r147-phys-derive.png`、`r147-phys-fundamental.png`、`r147-phys-materials.png`、
`r147-phys-mars-planet.png`、`r147-phys-mars-derive.png`。

---

## 五、`hud/universe3d.html` 改动清单（R146+R147）

- 新增 `spBindAttrs` / `SP_COLORS` / `SP_ENT_WORDS` / `SP_SRC_WORDS` / `spClauses` / `spClauseOf`，`window.__spBind = spBindAttrs`；
  `spParse` 三支改为消费分配结果。
- 抽屉新增「物理参数」`sec`（HTML）+ CSS（`#physList` 独立滚动区，避免把密度/载具/物品顶出屏幕）。
- 新增 `pcRender(group, planetKey)` / `physPaint()` / `__wbPhys`；抽屉首次打开惰性拉一次。
- `jscheck` 通过：`blocks: 1 / bad blocks: 0`，文件 659774 字节。

## 六、新增文件

```
scripts/wb_shot.py              Playwright 取证底座
scripts/spirit_flow.py          精灵端到端（Playwright 版，含阶段别名解析）
scripts/spirit_span_eval.py     归属评测（8 句 12 项）
scripts/r147_phys.py            物理面板取证
app/spirit_span.py              jieba 参照实现
app/physics_constants.py        物理常量总表
app/physics_constants_api.py    物理常量接口
```

## 七、还没做（下一轮候选）

- 「所有物理参数」的边界还没定：目前是**常量 + 派生量**（可读、来源可查）。
  若要真做求解（流体、热传导、刚体碰撞求解器），需要引入成熟库
  （如 Rapier / Bullet 的 WASM 版），而不是继续手写 —— 与「用开源」一致。
- 窄屏计划卡阅读顺序仍未重排（预演图占首屏）。
- 存量画质问题：树远景偏「棒棒糖」、草偏荧光绿、天空穹顶个别角度露白三角接缝、曲速星线完全一致。
- GUIDE 机器人形象仍未获用户表态。
