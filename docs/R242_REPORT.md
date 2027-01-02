# R242 报告：菜单收成三组、撤下六页、门牌号链看得见、插件市场真的能装

一句话：这轮不是加功能，是把「看一眼不知道是干啥、点进去还是空白」的入口和页面收拾干净 ——
菜单从 20 项乱铺收成 **3 组 14 项**（每项都有一句白话说明），用户点名不要的六页撤出菜单但保留可达，
门牌号链从「永远 0 块」变成能真的铸创世块 / 登记门牌号 / 邮件上链，插件市场从「一片空白」修到能验签安装。

## 行为对照（改之前 → 改之后）

| 用户看到的现象 | 改之前 | 改之后 |
|---|---|---|
| 左侧「更多入口」 | 20 项平铺，点进去一半是仪表盘/实验页，看名字也不知道干啥 | 世界 6 / 创作 4 / 系统 4，每项悬停一句话（例：「门牌号链 — 把外发邮件算成交易、出块后在 3D 里落方块的存证链」） |
| 商机 / 星图 / 驾驶舱 / 微观 / 加工仿真 / 意识体 | 各占一个入口，点进去是重复或看不懂的页 | 撤出菜单；老链接点进去页顶写明「这页是什么、搬去哪了 →」 |
| 门牌号链 | 链高 0，3D 一片黑，出块点了没反应 | 空态卡片说明 + 三个出口；点「铸第一块」立刻长出 #1 块 |
| 出块接口 | `POST /api/chain/seal` → 401 `login_required`（本机没登录） | 本机回环请求落到「本机操作者」，不再 401；底栏也改显示「本机操作者」 |
| 池子空时出块 | `nothing_to_seal`，链高永远 0 | 链高 0 且池空时封**创世块**，内容是本节点合规备案（真实登记） |
| 插件市场 | 空白页（正文 169 字），registry 一直「未加载」 | 显示 registry 名/验签状态/公钥/插件数/已装数；可筛选、可搜索、装完变「已安装 v0.1.0」 |
| 已装插件页 | 打不开（接口 404） | 显示 sim.demo + 启用/权限/卸载 + 审计 `registry_install` |
| AI 学习页 | 一进来就是 LoRA / 路由 / 阈值 / 基准集 | 顶部先给一段白话：这页怎么「让它越用越懂你」，四步对应下面各节 |

## 实现要点

### 1. 导航（`hud/nav.js`）
`MAIN` 不动（我的世界 / 首页 / 文件 / 邮件 / 设置）。`GROUPS` 重写成三组 14 项，元组从 `[href, 名]` 变
`[href, 名, 说明]`，渲染时把说明塞进 `title` —— 鼠标停一下就知道这页干什么，不用点进去猜。
底栏 `token() ? '已登录' : '未登录'` 改「本机操作者」：本机信任下链、市场、邮件本来就是可用的，写「未登录」是假信息。

### 2. 撤下的六页（`hud/js/retired.js`）
不是删文件（删了老书签全 404），而是页顶压一条深色说明条：这页原来是干什么的、已经并到哪、右边一个「去那边 →」。
`/hud/` 这种目录地址由 static 的 `html=True` 兜到 `index.html`，按 index 认，否则说明条不出现。

### 3. 门牌号链为什么「什么都看不到」——两个真 bug
- **写接口全 401**：`chain_api._need_uid` 只认 Bearer / `X-User-Id`，本机没登录 → 出块、登记门牌号、邮件上链全被挡。
  新增 `app/local_trust.py`：只有**回环地址**（127.0.0.1 / ::1 / testclient）且 `WB_LOCAL_TRUST != 0` 时，
  写请求落到固定本地账号 `local`（一行 `users`，一次创建）。局域网/公网请求照样要登录。
- **链永远是 0 块**：`seal` 池子空就回 `nothing_to_seal`，而空链上根本产生不出交易，死循环。
  `chain_core.seal` 补创世逻辑：`head_height==0 and pending==0` 时先提交一笔 `compliance_filing`
  （服务名/运营者/节点角色/地域，取自 `ensure_filing` 的真实备案行），再封进 #1 块。
  这样「第一块」封的是可核对的一条登记，不是演示数据；之后 `addr_register`、`mail_anchor` 逐块长上去。

前端：`chain3d.html` 加空态卡（标题「这条链还是空的」+ 三条路径 + 三个按钮），`chain3d.js` 加
`toggleEmpty()` / `firstSeal()`，`api()` 补 `Authorization: Bearer`（有 token 时）。

### 4. 插件市场空白——根因是路由没挂上
`main.py` 的 `_autoload_routers()` 只加载 `app/*_api.py`，且**导入失败只写 warning**。
实测日志：`router load failed plugins_api: name 'current_user_or_local' is not defined`，`tenant_api` 同错 →
`/api/plugins*` 13 条路由全部不存在 → 市场页拿到 404，看着像「空市场」。

修法：
- `app/auth.py` 加 `current_user_or_local`（本机信任兜底）；
- `app/tenant.py` 加 `tenant_or_local` / `require_role_or_local`：没登录时用 `ensure_free_tenant` 给本机操作者建
  个人租户（`data_residency='cn'`、free 订阅），插件安装全部记在这个租户下（实测 `t_ccd6cdab`）；
- `plugins_api` 全部依赖换到上面两个，`import` 修好。

同时把市场页补成能用的样子：类型筛选 chips、搜索、每项显示 类型/验签/sha256 前缀/许可/作者、
已装则显示「已安装 vX」而不是再给一个安装按钮。

### 5. AI 学习页（`hud/evolve.html`）
标题「进化（样本 → 路由 → 基准）」→「AI 学习（教它听懂你）」，「真 LoRA」→「训练自己的模型」，
并在最上面加一段白话：收集说法 → 归纳说法 → 出题考试 → 想更彻底就训练小模型，并点明
「页面里的路由 / 阈值 / 基准 / test 是这四步的工程叫法」。下面原有的 R89/R90/R91 实验记录一字未改。

## 取证

| 截图 | 内容 |
|---|---|
| `docs/screenshots/r242-a-nav-groups.png` | 左侧三组 14 项 + 悬浮说明（探针同时打印每组的 title 文本） |
| `r242-d-chain-empty.png` | 全新工作区打开链页：空态卡 + 三个出口，链高 0 |
| `r242-e-chain-first-block.png` | 点「铸第一块」→「已铸第 1 块 · 封装 1 笔交易 · 摘要 …」，空态消失 |
| `r242-g-chain-3-blocks.png` | #1 备案 / #2 门牌号 / #3 邮件锚定，3D 三个方块 + 底栏「本机操作者」 |
| `r242-h-chain-mail-tab.png` | 邮件页签里「第一封门牌号邮件 · 已入链 #3」 |
| `r242-c-market.png` | 市场：registry 名 + 强制验签 + 公钥 + 1 个插件 + 已装 1；sim.demo「已安装 0.1.0」 |
| `r242-j-installed-plugins.png` | 已装页：sim.demo 启用/权限/卸载 + 审计 `registry_install` |
| `r242-f-retired-banner.png` | `/hud/` 落到旧驾驶舱页时，页顶是「已从菜单撤下…去那边 →」 |

脚本与判据：
- `scripts/r242_ui.py`：打印三组 nav 文本与每项 title；链 1 块；市场 1 行、正文长度、已装标记。
- `scripts/r242_empty.py`：`chainEmpty` display `flex` → 点按钮 → `blocks [1]` → display `none`；`/hud/` 说明条文本非空。
- `scripts/r242_chain_flow.py`：`blocks [1,2,3]`、`addrs ['wasily@wb']`、`mails 1`、空态 `none`。
- `scripts/r242_installed.py`：已装页正文含「已安装 1 个」「示例仿真插件」。
- `pytest -k "chain or mail or addr or site or hud or nav or plugin or tenant or group"` = **149 passed / 2 failed**；
  两条失败是 `test_r52_group_chat::test_at_ai_runs_real_tool`、`test_r94_group_reply::test_at_all_with_open_question_speaks_once`，
  用 `git stash -u` 复跑同样失败 → 与本轮改动无关（AI 回复内容断言，属本机模型输出波动）。

## 踩坑

1. `_autoload_routers()` **静默吞异常**：一个 `NameError` 能让 13 条路由整块消失，而前端只看到「空白/404」。
   以后改任何 `*_api.py` 的 import，务必看启动日志里的 `router load failed`。
2. `chain3d.js` 的 `api()` 一开始连 `Authorization` 都不发 —— 页面「看起来有按钮」但所有写操作都是 401。
3. 空态卡用 `position:absolute;inset:0` 盖 stage 时，`pointer-events:none` 放外层、卡片本身 `auto`，
   否则点击穿透到 three.js 的画布拾取，卡片按钮点不动。
4. 视觉上「链高 0 + 3D 黑」不等于页面坏了，但用户第一反应一定是坏了 —— 空态必须是**文字 + 出路**，不能靠猜。
5. 改测试别改口径：`test_nav_links_cover_every_page` 原来要求「每一页都能从菜单进」，与用户这轮的决定相反，
   改成「现役页必须在菜单、撤下页必须不在菜单且有说明条」，把产品决定写进断言。

## 未决（等用户拍板）

1. 插件市场要不要开放「免登录安装外部 registry」的开关 UI（现在默认本机信任已可用，但 `WB_LOCAL_TRUST=0` 只在环境变量里）。
2. 撤下的六页是长期保留说明条，还是下一轮直接删文件 + 301 到替代页。
3. 浮层跑 3D 时宿主页同时吃 GPU（R241 遗留，老机器约 5 fps），要不要「进世界时父页暂停动画」。
