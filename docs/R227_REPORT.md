# R227 报告：宇宙页不再有对抗玩法，游戏只建在自己的世界里

一句话：**把宇宙 3D 页的「开火 / 击落」整块拆掉，另做一套挂在 `world_id` 上的世界游戏系统**（可建、可删、算成绩、出排行榜），只有一个真能玩的模板「星尘收集」，纯收集、无对抗。

## 一、为什么这么切

宇宙页是多人在同一个宇宙里飞的公共视图，摧毁/对抗属于具体玩法的范畴，不该污染公共视图，也不该让「谁打了谁」变成宇宙的默认事实。所以按系统的两层结构拆：

- **宇宙页**（公共）：飞行、扫描、采集数据碎片、曲跃迁，**没有任何敌方单位**。
- **世界**（私有）：游戏是世界的附属物，表里带 `world_id` + `owner_id`，按世界隔离，只有建的人能删。别人的世界看不到你的游戏，也不影响公共宇宙。

## 二、宇宙页删了什么（`hud/universe3d.html`）

| 位置 | 原来 | 现在 |
|---|---|---|
| 右栏 HUD 行 | 「击落 N 架 / 存档」 | 只留「存档」（容器 `#hudKills` 保留，内容只剩存档按钮） |
| 底部操作提示 | `X` 开火 | `G` 我的游戏 |
| 任务列表 `MISSIONS` | 含 `kill`「击落 1 架无人机」 | 只剩 `scan` / `collect` / `warp` |
| 统计 `stats` | 有 `kills` 字段（初值 + `loadState` 两处） | 无 `kills`；现为 `collected/deaths/distance/scanned/warps` |
| `spawnEnemies()` | 生成敌方单位并逐帧更新 | 函数整块删除（连同调用处） |
| `stepEnemies(dt)` | 敌人移动 + 尾迹衰减 | 只保留尾迹 `tracers` 衰减（主循环仍调用该函数名） |
| 雷达 | 敌方红点 | 已删 |
| `interact()` | 有 `kind === 'enemy'` 分支 | 已删 |
| `fire()` | 开火判定 + 命中效果 | 整函数删除，原位留一行注释 |
| 按键 | `KeyX` → `fire()` | `KeyG` → `/hud/games.html` |
| `__uni3d` 导出 | 有 `fire` | 移除 `fire`；`enemies` 保留为空数组（老脚本访问不报错） |

## 三、新增的世界游戏系统

**表**（`app/migrations/114_world_games.sql`）
- `world_games`：`gid`（唯一）、`world_id`、`owner_id`、`name`、`kind`、`config_json`、`plays`、`best_score`、时间戳
- `world_game_runs`：`gid`、`user_id`、`score`、`duration_ms`、`detail_json`、`created_at`

**逻辑**（`app/games.py`）
- `KINDS` 只有 `collect`「星尘收集」，默认 `duration_s=30 / orbs=18 / world_size=1000`。宁少而真：先把手感做对，再谈模板数量。
- 硬闸：`MAX_SCORE=5000`、`MAX_DURATION_MS=15min`，越界直接 400，前端塞不了离谱分上排行榜。
- 命名闸：`BANNED_WORDS=("战争","击杀","击落","开火","射杀","屠杀","血洗","轰炸","导弹","枪")`，命中返回 `war_not_allowed`——**做了也不许叫战争名**。
- 排行榜按「每人最好一局」聚合（`GROUP BY user_id` 取 max），避免一个人刷满整张榜。

**接口**（`app/games_api.py`，靠 `*_api` 命名被 `app/main.py::_autoload_routers()` 自动挂载）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/games/kinds` | 模板列表，带 `war_allowed=false` |
| GET | `/api/games?world_id=&owner_id=` | 按世界/创建者列游戏 |
| GET | `/api/games/stats` | 全局计数 |
| POST | `/api/games` | 建游戏（需登录，401 `login_required`） |
| GET | `/api/games/{gid}` | 详情 |
| DELETE | `/api/games/{gid}` | 删（非本人 403） |
| POST | `/api/games/{gid}/score` | 交成绩 |
| GET | `/api/games/{gid}/scores` | 排行榜 |

**前端**（`hud/games.html`，三栏，口径与 `chain3d.html` 一致：`left:208px;right:404px;top:0;bottom:44px`）
- 左 264px：世界下拉（读 `/api/worlds`）+ 本世界游戏列表
- 中：canvas 舞台（网格 + 脉冲星尘 + 三角玩家；方向键/WASD，速度上限 300，拾取半径 34，`0.02^dt` 摩擦）
- 右 372px：新建（名字 + 模板 + 「建到我的世界」/「删除」）+ 排行榜
- 时间到自动 `POST .../score` 并刷新排行榜；只读钩子 `window.__wbgames`（`state()/worlds()/kinds()/pick(gid)`）

**入口**：`hud/nav.js` 的 MORE 列表在「我的星球」后加 `['games.html','我的游戏']`；`hud/planet.html` 顶栏加「本世界游戏」。

## 四、取证（`scripts/r227_games.py`，19 项，API ∩ 页面双通道）

宇宙页 5 项
- 残留词扫描 = `[]`（开火/击落/无人机/炸弹/战斗 一个不剩）
- `__uni3d.fire = false`，`enemies = 0`
- 任务 = `['scan','collect','warp']`
- `stats` keys = `['collected','deaths','distance','scanned','warps']`（无 kills）
- 按 X 前后 stats 完全一致（键没了，动作也没了）

游戏系统 14 项
- 模板只有 `collect`，`war_allowed=false`
- 未登录建游戏 401；登录后建成功 `gid=g_589436`
- A 世界查得到 1 个 / B 世界 0 个（真隔离）
- 「击落无人机大赛」→ 400 `war_not_allowed`
- 他人删 403，本人删 200
- 两局不同分：`best=30 plays=2 mine=30`
- 排行榜每人只留最好一局：`#1 用户1=30(2局) / #2 用户2=5(1局)`
- 越界分 400
- 页面下拉当前世界 = `w_lib_t_193eae80`，列表 1 条且选中态正确
- 「开始」「排行榜」都在；点开始 `running=True`，画布非背景像素 4.7%
- 全程无 JS 报错

截图：`docs/screenshots/r227-a-universe-no-war.png`（宇宙页无战争元素）、`r227-b-games-list.png`、`r227-c-games-playing.png`、`r227-d-games-after-delete.png`；自检明细 `r227-selftest.txt`。

## 五、两个坑（记下来，下轮别再踩）

1. **注释也是文本**。第一次把删掉的开火代码原地留了「击落 1 架无人机 / 开火」的说明注释，取证脚本扫 `document.documentElement.innerHTML`，把注释一起扫出来报「残留 = ['开火','击落','无人机','战斗']」。改写成「对抗类玩法 / 敌方单位」后清零。页面内任何用来自证「没有战争」的扫描，注释必须一起清。
2. **测试自己造的假 world_id 会骗过自己**。脚本一开始把 `world_a="r227-world-a"` 塞进 `<select>`，浏览器对不存在的 option 会把 `value` 置空 → 页面变成「全部世界」，服务端又收到空串当 None → 反而列出了那个游戏，隔离判据形同虚设。改成从 `/api/worlds?limit=50` 取真实 `world_id` 后，`世界=w_lib_t_193eae80（期望 w_lib_t_193eae80）` 才算真验。
3. 顺带修了一个视觉 bug：游戏页遮罩原来带 `backdrop-filter: blur(2px)`，把底下 HUD 的「时间 / 星尘」糊成一团脏字。遮罩只用半透明底、HUD 抬到 `z-index:3`，字就干净了。

## 六、结论与下一步

- 本轮交付：宇宙页彻底无对抗玩法，游戏系统按世界隔离且真能玩，19/19 取证通过。
- 未做（需要你定）：模板是否再加（现在只有收集类）；门牌号自有域名后缀 / 密钥导出迁移（R225 遗留）；链的多节点真实组网（`nodes=1`，R225 遗留）。
