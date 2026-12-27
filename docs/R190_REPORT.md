# R190：AI 建模长进世界——对话一句，城市里真的立起那张桌子

## 这一轮纠正的方向

R189 我把「一句话建模」接进了副驾，收尾时给的两条下一步是「补工业加工件 / 做加工工艺图层」。用户当场否掉：

> ai的方向是是实现世界里边的模型的创建，你怎么又往 cnc 方向揍了呢

这句话把方向钉死了：**AI 建模的落点是世界（`hud/universe3d.html` 的城市场景），不是工业件、不是 CNC 工艺**。用户从 R170 起反复说的原话是「工作台里边的要可以实现 ai 三维建模，通过和 ai 对话就在线建模了」——此前模型只活在副驾的小窗（`hud/model3d.html`）里，看完就没了，世界里什么也没长出来。

所以这一轮做的是一条完整链路：**在世界里对精灵说一句话 → 出计划卡（带现状/预演鬼影）→ 确认 → 四段工序 → 桌/书架真的立在人行道砖上 → 接着说「再高一点」原地改 → 说「撤销」退回上一版**。

## 做了什么

### 1. 建模挂在「旧解析认不出」的最后一道，零冲突

世界的精灵原本只认「太阳高度 / 能见度 / 云量 / 树密度 / 行人密度 / 放一辆车 / 立一栋楼」这些确定量。建模没有另造一套 UI，而是挂在 `spParse()` **返回空数组之后**：

```
spHandle(text)
  → spParse(text) 有结果 → 原来的计划卡（车/楼/场景量）
  → spParse(text) 为空   → spModelAsk(text)  ← 新增：一句话建模
```

这样「给我一辆红色的车」「盖一栋 60 米的楼」「雾大一点」仍走各自分支，实测 `spParse('做一个 1.2 米的餐桌')` 返回 `[]`，计划卡 0.3–0.4 s 就出来，互不抢路。

`spModelAsk` 先 `POST /api/model3d/compose` 拿到 parts，再塞成一条 `kind:'model'` 的计划项交给 `spPlanCard` —— 确认卡、四段工序状态机、结果帧截图**全部复用既有那套**，只是 `<code>SP_STAGES.model = ['选位','备料','建模','验收']</code>`。

### 2. 落位必须按自身占地，不能沿用物品那条线

第一版落点照抄物品的 `x = 6.4`，截图一看 1.2 m 的餐桌摆在**车道边线**上——`deckY(x,z)` 把 `|x| >= 7.0` 才当人行道，6.4 其实压在南北向沥青上。

改成 `spModelSite(w,d)`：`x = STREET_HALF + max(1.0, w/2)`（1.2 m 桌 → x=8.0），沿 z 逐段避让已有件。断言 `x >= 7.0`。计划卡上写明「模型件按自身占地占位（人行道内侧 x=7.8 m 起，撞到已有件就往后让）」。

### 3. 结果帧：取景与标记各改一档

- 取景 `d = max(4.2, dmax*2.6)` 太近，桌只拍到一角 → 改 `d = max(6.5, span*4.6)`、`y = p.y + bb.h*0.5`。
- 标记原本只有两档（楼：粗柱高环；车/物品：细杆矮环）。模型件比车更小更薄，沿用车的标记就是一根 2.6 m 粗柱把整件罩住 → 新增第三档 `p.mdl`：细针 `br=0.035`、`h=max(0.55,min(1.6,d*0.14))`、环画在**地面**且半径 0.92/1.10（比桌面外沿大，俯拍露得出来）。

### 4. 后端「再高一点」改的是 `xf.s`——前端必须认三轴缩放

这是最容易骗人的一处。`revise()` 对尺寸类修订**不动 parts**，只改 `xf.s`（三轴缩放），reply 说「当前 1.20 × 1.38 × 0.70 m」。前端原只认标量 `s`，于是画面上还是 1.20——**等于 AI 在骗人**。

修：`spModelMesh` 支持 `xf.s` 三轴 + `xf.ry`；新增 `spMdlSpec(mdl, bbRaw)` 统一把外廓乘上缩放，落位间距、取景、鬼影预演全部吃这个 bb。

### 5. 步骤条 chip 与建模工序对不上

`SP_STEP_NAMES` 是固定表（选址/材料/施工/验收），建模件走「选位/备料/建模/验收」。加 `let SP_STEP_CUR`，`spExecute` 每步开始时按 `SP_STAGES[it.kind]` 切换，`spRenderStep` 读 `SP_STEP_CUR[k]`，`SP_STEP_ALIAS` 补 `备料:1, 建模:2`。

### 6. 改完之后必须能撤

模型修订是**原地换几何**（旧 mesh dispose、新 mesh 顶同一坐标），日志写 `kind:'edit'`。而 `spUndo` 的 edit 分支只认 `bld`/`car`，落到模型上会去读 `last.prev.h`（undefined）——撤销等于把桌子改坏。

修：修订时记 `prev:{spec: 旧 spec 副本}`、`target:'model'`；`spUndo` 新增模型分支，按旧 spec 重建 mesh、坐标/来路不动，并在话里报「把模型退回改之前那一版（原尺寸）」。

### 7. 副驾多一个「▦ 放进世界」入口

`hud/copilot.html` 的模型卡原来只有「◫ 打开三维视图」（看小窗）。加「▦ 放进世界」，地址 `/hud/universe3d.html?build=<brief>`，复用同一个自绘窗体 `mdl`。世界页为此加 `?build=` 深链（进来就说话、自动出计划卡）+ `?embed=1` 模式（不加载 `nav.js`、隐藏 `#hudNav`，`getComputedStyle(hudNav).display === 'none'` 已实测）。

## 踩到并修掉的坑（按发现顺序）

| # | 现象 | 原因 | 改法 |
|---|---|---|---|
| 1 | 世界页首跑取证 120 s 超时 | `?build=` 深链不带 `&land=1`，页面停在星图，`surface.active` 永假 | 脚本走 `land=1` + `ENTER_SURF_JS` 手动落地 |
| 2 | 餐桌摆在车道上 | 落点沿用物品线 x=6.4，`deckY` 判据是 `abs(x)>=7` | 改 `STREET_HALF + max(1.0,w/2)` |
| 3 | 结果帧只拍到桌角、被白柱糊住 | 取景太近 + 标记沿用车的档位 | `d=max(6.5,span*4.6)`；新增 `mdl` 细针档 |
| 4 | 「再高一点」后端说 1.38 m、画面还是 1.20 m | revise 只改 `xf.s`，前端只认标量 `s` | `spModelMesh` 支持三轴 + `spMdlSpec` 统一 bb |
| 5 | 步骤 chip 显示「选址/材料/施工」，与「选位/备料/建模」打架 | `SP_STEP_NAMES` 是写死的表 | `SP_STEP_CUR` + `SP_STEP_ALIAS` |
| 6 | 撤销模型修订会把桌子改坏 | `spUndo` 的 edit 分支只认 bld/car | 记 `prev.spec`，新增模型撤销分支 |
| 7 | 结果帧在面板里占满整块对话区 | 修订结果帧宽 620 | 收到 500 |

## 取证

三支脚本，全过：

- `scripts/r190_probe.py` → `RESULT R190-PROBE-OK`：餐桌 6 构件 `bb=(1.2,1.2,0.7)`；书架 23 构件 `(0.9,1.936,0.32)`；椅子 8 件 `(0.46,0.9,0.484)`；花瓶 2 件 `t=cyl,lathe`；台灯 4 件 `t=cone,cyl,sph`；机器人 23 件；「给我一辆红色的车」返回 car（9 件）；「亮一点」退 block 占位（前端据此拒绝当模型）
- `scripts/r190b_revise.py` → `RESULT R190B-PROBE-OK`：「再高一点」走 revise、bb 不变（因走 xf.s）；「换成木头的」→ revise；「涂成黑色」→ 颜色变；「腿细一点」→ revise；「再宽一点」→ revise
- `scripts/r190_world.py` → `RESULT R190-OK`（端到端）：计划卡 0.3–0.4 s；落点 `x=8.00 m、z=69.8 m`（人行道内侧）；四段工序文案齐全；修订 `h 1.20 → 1.38`；`?build=做个书架，1.8 米高&embed=1` 深链带出「做一个 书架」23 构件
- `scripts/r190c_undo.py` → `RESULT R190C-PROBE-OK`：1.20 → 1.38 → 撤销 → 1.20，x/z 原地未动

截图（`docs/screenshots/`）：

- `r190-a-plan.png`：说「做一个 1.2 米的餐桌」→ 计划卡「新建 1.20×1.20×0.70 m / 6 构件 / AI 建模」+ 右半幅「现状→预演」半透明鬼影
- `r190-b-world.png`：确认后四段「选位/备料/建模/验收」逐条 + 预演图
- `r190-b-result.png`：1.2 m 餐桌四腿立在人行道砖上，车行道在左，细蓝针标记
- `r190-e-revise.png`：「再高一点」后同一张桌子变高（1.38 m），原地未挪
- `r190-d-look.png`：点「去看它干活」后俯视街区，桌在准星下方人行道
- `r190-c-embed.png`：`?build=做个书架，1.8 米高&embed=1`，无左侧菜单，自动出书架计划卡
- `r190-f-undo.png`：撤销后回到原尺寸

## 已知局限（不藏）

- **模型没有碰撞体**。模型件不投 Rapier 刚体（多件组合会各自弹飞），因此精灵与行人会从它身上穿过去。
- **落位只有一种策略**：人行道内侧一排、沿 z 避让。还不支持「放到我指定的位置 / 桌面上 / 室内」。
- **改模型的语义仍有限**：颜色、材质、整体三轴缩放能改且能撤；「这两块板间距改成 15 公分」这类带约束的改法不支持。
- **跨会话持久化未验**：模型件跟着 `SP.delta.items` 走同一条推送/拉取，本轮只证实「推上服务端」，没在多设备上验证「另一台机器能看到这张桌子」。
- **取证在真实世界里造过一件**（餐桌 x=8.0/z=69.8，v179）。收尾已用 `spDel('item')` + 服务端 delta 修正把它清掉（`w_lib_t_6f7b1dea` v179 → v180，`items=0`）。

## 改了哪些文件

| 文件 | 改了什么 |
|---|---|
| `hud/universe3d.html` | embed 脚本；`SRC_CN` 加 `ai`；`MDL_MAT`/`spMdlMat`/`spMdlPartGeo`/`spModelMesh`/`spMdlSpec`/`spModelSite`/`spGhostModel`；`spAddItem` model 分支；`spMdlLast`/`spModelRevise`（含 prev 副本）/`spModelAsk`/`spSayCantDo`；`SP_STAGES.model`；`SP_STEP_CUR`+`SP_STEP_ALIAS`+`spRenderSteps`；`spPlanCard` model 行/落点/鬼影；`spExecute` model doOne；`spMarkAdd` mdl 档；`spUndo` 模型撤销分支；`spBoot` `?build=` 深链；placeholder + chips |
| `hud/copilot.html` | `.mopen b.gh` 样式；`cardHtml` model 分支加「▦ 放进世界」（`data-world`）；`bindMdl` 双绑定 |
| `scripts/r190_probe.py` | 新，后端 11 类构件/尺寸断言 |
| `scripts/r190b_revise.py` | 新，修订 5 句断言 |
| `scripts/r190_world.py` | 新，端到端（落点/工序/修订/深链） |
| `scripts/r190c_undo.py` | 新，修订撤销端到端 |
| `scripts/r190_cleanup.py` / `r190_delta.py` / `r190_delta_fix.py` | 新，清理取证残留（前后端各一遍） |
| `docs/screenshots/r190-*.png` | 7 张 |
