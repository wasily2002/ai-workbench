# R228 报告：游戏回到世界里 —— 星球页弹窗里直接玩，引擎抽成一份共用

一句话：**游戏不再是一个「要跳过去看的独立页」**。在「我的星球」页点「本世界游戏」，屏幕中间弹出工作台弹层，里面就是这个世界的游戏列表 + 排行榜 + 能直接玩的画布；同时把游戏引擎从页面里抽到 `/hud/js/stardust.js`，游戏工作台与星球页跑的是**同一份代码**。

## 一、为什么要做这一轮

R227 把游戏系统挂到了 `world_id` 上（游戏只活在自己的世界里），但入口还是 `hud/games.html` 一个独立页：看世界 → 点按钮 → 跳页 → 再选游戏 → 开始。对用户来说，「世界」和「世界里的游戏」被拆成了两个地方。这一轮把游戏**放回世界页**，并且顺手修掉 R227 留下的一个真 bug（见第四节）。

## 二、引擎抽离（单一实现）

新增 `hud/js/stardust.js`（7,193 B）：`window.WBStardust`

| 能力 | 说明 |
|---|---|
| `new WBStardust(canvas, hostEl)` | 画布跟着宿主实测尺寸走（`ResizeObserver`，弹窗开关/窗口缩放都会触发） |
| `start(cfg, {onTick, onEnd})` | 开局；`cfg = {duration_s, orbs, world_size}` |
| `hurry()` | 只用于把一局缩短，不改计分口径（`duration_ms` 仍按 `duration_s` 记） |
| `stop()` / `state()` | 停局 / 读状态（running、剩余秒、分数、拾到数、船坐标） |

关键一条：**它只在 running 时吃键，并且走捕获阶段 + `stopPropagation`**。星球页本身用 WASD 走人（`hud/js/viewmodes/input.js` 在 `window` 上冒泡监听），不在捕获阶段拦下的话，在弹窗里玩游戏会顺手把星球上的角色也开走——取证里专门有这一项。

`hud/games.html` 的旧内联 `physics/draw/loop` 全部删除，改成 `ENG.start(S.game.config, {...})`；`hud/planet.html` 弹窗用同一个 `WBStardust`。

## 三、星球页内嵌（`hud/planet.html`）

- 顶栏「本世界游戏」由 `<a href>` 改成按钮 → 打开屏幕居中弹层（`min(1120,88vw) × min(740,82vh)`，蓝黑＋`Noto Sans SC`，不弹浏览器窗口、不新开标签）。
- 弹层三块：中间画布（`#gmStage`）、右侧「这个世界的游戏」列表 + 「排行榜（每人最好一局）」、底部「游戏工作台 / 新建」＋「开始」。
- 开弹层时按 `world_id` 拉 `/api/games`；世界里没游戏就禁用「开始」并给出空态引导（不是假装能玩）。
- 结算走 `POST /api/games/{gid}/score`，写完刷新弹层里的排行榜与「最高 / 我的最好」。
- `Esc` 或 `×` 关闭时 `eng.stop()`，WASD 交回星球角色。

## 四、顺手修掉 R227 的一个真 bug

`hud/games.html` 当时只读 `localStorage.getItem('wb_token')`，**没有像其它工作台页那样把地址上的 `?token=` 落进 localStorage**（`files.html`/`micro.html`/`evolve.html` 都有这一步）。后果是：从带 token 的链接进游戏页，页面自己的写接口全是 401 `login_required`——R227 的取证只验到「点开始能进局、画布有画面」，没验页面自己提交成绩，所以这条漏了。本轮第一次跑就抓到：

```
head  结算：0 分 | 拾到 0 / 18 颗星尘 · 成绩没记上（login_required）
```

修法是两页都补一行（`games.html` 与 `planet.html` 各一处），并在取证里把「页面自己结算入库」变成硬判据。

## 五、取证（`scripts/r228_game_in_world.py`，13 项）

| # | 判据 | 实测 |
|---|---|---|
| 1 | `/hud/js/stardust.js` 可静态加载、只有收集玩法 | 7,193 B |
| 2 | 工作台用的是同一份引擎（无旧内联 physics/draw） | true |
| 3 | 工作台回归：点开始进局有画面 | running=True，非背景 4.5% |
| 4 | 工作台一局正常结算入库 | plays 1 → 2 |
| 5 | 「本世界游戏」是工作台内按钮（不跳页） | true |
| 6 | 弹层屏幕居中且在视口内 | 1120×740，中心 750,500 / 视口 1500×1000 |
| 7 | 弹层列出真实游戏、选中、榜有数据 | gid=g_7ebd78，列表 2 条，榜 1 行 |
| 8 | 弹层里点开始真的进局 | running=True，非背景 4.5%，星尘 1 |
| 9 | 玩的时候 WASD 不动星球角色 | 坐标/速度 `0 , 46` → `0 , 46` |
| 10 | 弹层里一局写进同一个游戏、榜刷新 | plays 2 → 3，结算 score=1 |
| 11 | 关掉弹层引擎停、WASD 交回角色 | `0 , 46` → `-25 , 46`，17 km/h |
| 12 | 没游戏的世界给空态（开始按钮禁用） | 「这个世界还没有游戏…」 |
| 13 | 全程无 JS 报错 | `[]` |

截图：`docs/screenshots/r228-a-games-standalone.png`（游戏工作台）、`r228-b-planet-modal.png`（弹层居中）、`r228-c-planet-playing.png`（弹层里在玩、星球 HUD 坐标未变）、`r228-d-planet-settled.png`、`r228-e-planet-empty.png`（空态）。明细 `r228-selftest.txt`。

## 六、结论与下一步

- 交付：游戏引擎单点维护；世界页内直接玩；两页共用一套成绩/排行榜；13/13 取证通过。
- 仍留（需要你定）：游戏模板只有「星尘收集」一种；弹层里还没有「在这个世界里新建」表单（现在引导到游戏工作台，避免两处各写一套新建逻辑）；R225 遗留的门牌号自有域名后缀 / 密钥导出迁移、链的多节点真实组网仍未做。
