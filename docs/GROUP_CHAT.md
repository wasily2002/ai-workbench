# 群聊（Group）：把 AI 拉进群，@ 它就干活（R52）

对标用户给的那条视频：「我把 Codex 拉进了群聊，终于在聊天里用上 AI 了」。
入口：顶部导航 **群聊**（`/hud/group.html`），在「副驾」右边。

## 1. 为什么不是再造一个聊天框

工作台已经有副驾（单人对一个 AI）。群里要的是另一件事：**一条线上有多个 AI 员工，各管一摊**，
而且它们必须真的能动手——查文件、读扫描件、列世界、走室内路线、发算力任务单。
所以每个 AI 成员背后都是一个真的 `ai_sessions`：

| 群里的东西 | 背后的东西 |
| --- | --- |
| 群 | `chat_groups`（084） |
| 成员（人 / AI） | `chat_members`，AI 成员多两个字段：`model`、`session_id` |
| 一条消息 | `group_messages`，AI 的话带 `meta_json`（工具与耗时） |
| AI 员工的「脑子」 | 副驾同一套技能规划 + 进化样本 + 副作用确认 |

好处很实在：群里问「读一下这份报价单.pdf」，走的是和副驾完全一样的 `doc.read`（含 R51 的表格还原），
出错、降级、没装 OCR 的提示也与副驾一致，不用维护第二套行为。

## 2. 三条硬规则

1. **不 @ 不说话。** 没点名时一条 AI 消息都不入库——群里最烦的就是机器人抢话。
2. **`@名字的一部分` 也算点名。** 群里没人打全名，`@报价` 能喊到「报价助手」。
3. **`@所有人` 才是全体。** 不把 `@AI` 当全体：默认成员本来就叫「AI 助手」，
   把 `@AI` 解释成全员，会让每次点名都变成全员刷屏（这版第一稿就踩了，测试钉住）。

## 3. 每个 AI 员工可以挂不同的权重

`PATCH /api/group/groups/{gid}/members/{mid}/model`。同一个群拉两个 AI，一个挂 1.5B、一个挂 3B，
同一个问题让它们各答一句，直接对比——这是本机能做到的最便宜的「模型评测」。

- 不指定权重 = 只用工具模板回答（快，几百毫秒）；
- 指定了权重 = 让那个模型用自己的话讲结论（慢，1.5B 在 CPU 上约 10–20 s/句），并在成员栏里显示它挂的是哪个。

## 4. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/group/groups` | 群列表（含人数、消息数） |
| POST | `/api/group/groups` | 建群；自动带「我」+ 一个「AI 助手」 |
| GET | `/api/group/groups/{id}` | 群 + 成员 + 最近 300 条消息 |
| DELETE | `/api/group/groups/{id}` | 删群（连带删掉各 AI 成员的会话与 action 记录） |
| POST | `/api/group/groups/{id}/members` | 拉人 / 拉 AI（`kind=ai` 可带 `model`） |
| DELETE | `/api/group/groups/{id}/members/{mid}` | 移出群（AI 成员连会话一起删） |
| PATCH | `/api/group/groups/{id}/members/{mid}/model` | 换某个 AI 员工的权重 |
| POST | `/api/group/groups/{id}/messages` | 发一条消息，返回被 @ 的 AI 的回复 |

## 5. 界面

- 左：群列表 + 新建群；中：消息流（人名 + 色块头像 + 工具小标签）；右：成员栏 + 「拉一个 AI 进群」；
- 输入框上方一排 `@某人` 的快捷条，点一下直接补进输入框；
- 消息里的工具结果压成一枚小标签（`workspace.overview · 5ms`），不把整张工具卡塞进群聊刷屏；
- ≤900px：左右两栏变成抽屉（左上 ≡ / 右上「成员」），导航前排只留 3 个入口，其余折进「更多」
  ——以前手机上 11 个入口直接溢出被裁掉，群聊和副驾根本点不到。

## 6. 验收

- `tests/test_r52_group_chat.py`（8）：建群自带人 + AI、不 @ 不说话、@ 了真调技能（断言 `time.now`）、
  部分名字匹配、`@所有人` 叫全体、未知名字不触发、成员换模型、删群清会话、点名解析单测；
- `tests/test_r52_group_ui.py`（4）：导航入口与窄屏折叠、页面接线、只被 @ 才说话的提示、气泡空白回归；
- 截图：`docs/screenshots/r52-group-chat.png`、`r52-group-mobile.png`。

## 7. 已知短板

- 回复是**一次性**返回的（不是 SSE 流式）：群里先显示「正在想…」，整段回来再画。多 AI 成员时是**串行**执行，
  两个都挂权重会等两倍（llama.cpp 上下文本来也不能并发）。
- 群里不做 Markdown 表格渲染（避免刷屏），要看表格请点进副驾那条会话；
- 没有「AI 之间互相接话」（多智能体讨论），也没做已读/未读、附件拖拽进群；
- 群与成员都还没有权限模型（单机工作台只有一个操作者）。

## R53：群里真的能改代码、跑命令（本机版 Codex）

R52 只做到「@ 它就答一句」，离视频里那个体验还差一层：**它得真的动手**。R53 把这一层补上。

### 群里能说的三句话

| 说 | 走 | 副作用 |
| --- | --- | --- |
| `仓库现在什么状态` / `改了哪些` | `git.status` | 只读 |
| `跑一下测试` / `跑 git status` | `shell.run` | 要确认 |
| `把 docs/x.md 里的 "旧" 改成 "新"` | `code.edit` | 要确认，自动备份 + 回 diff |

引号（`""`、`“”`、`「」`）必须给：不给就不知道改哪一段，改错了比不改更糟。

### 三个硬约束（`app/dev_agent.py`）

- **改文件前备份**（复用 `fs_edit.write_text`），改完回 unified diff，`+n / -n` 写在气泡里；
- **命令只跑白名单**：`git / python / node / npm / npx / pytest / dir / type`；
  带 `| & ; > < \` $` 与换行的一律拒绝——群聊不是终端，一句 `@AI 跑个 rm -rf` 不能删项目；
- **60 s 超时、4 KB 截断**，`pytest` 自动换成仓库 `.venv` 里的解释器（否则跑的是系统 python，依赖全缺）。

### 流式（SSE）

`POST /api/group/groups/{gid}/stream`，事件序列：

```
human → start → plan → (tool) → delta* → (pending) → msg → end → done
```

- `delta` 逐段吐字，气泡里边写边显示；
- `pending` 停下等一句「确认执行」（`POST /api/group/groups/{gid}/members/{mid}/confirm`）；
- 确认**只对「上一条确实停在待确认」的消息有效**，否则 409 `nothing_pending`——连点两下不会把命令重跑；
- 确认是「重放那一句 + confirm=True」，不是放行一个长期令牌：权限是这一句话，不是以后都行。

### 一个必须记住的坑：路由不能看上下文

群里发给模型的 `message` 是带群上下文的整段提示（`群聊最近几条：… 现在被点名的问题：…`）。
如果拿这整段去路由，**上下文里上一句「仓库现在什么状态」会把这一句「把 x 改成 y」也判成 git.status**。
所以 `respond_events(..., route_text=)` 单独传用户这一句给 `plan_any`，上下文只喂模型、不喂路由。

### 入口

- 顶部导航「群聊」（`hud/nav.js`，在「副驾」右边；≤900 px 折进「更多」）
- 驾驶舱 `hud/index.html` 新增「群聊 · 把 AI 拉进群」卡（R53）
- 直链 `/hud/group.html`

### 测试

`tests/test_r53_dev_agent.py`(9)、`tests/test_r53_group_stream.py`(5)：真落盘、备份、白名单拦截、
路由不被上下文带偏、流事件顺序、待确认不许自跑、非待确认拒绝确认、SSE 头与 400 空文本。

## R54：微信式三栏 + 加人不是起名，是选岗位

### 布局（左中右，右栏按需滑出）
- 左栏 264 px：联系人列表（方形色块头像 + 群名 + 最后一句 + 时间），选中项高亮；
- 中间：对话区，气泡、流式、工具卡、确认按钮都不变；
- 右栏不再常驻：`.side` 改成绝对定位覆盖式抽屉（`body.panel .side{transform:none}`，宽 308 px / 移动端 88vw），
  点顶部「成员」滑出，「✕」或点对话区收回。不占位，窄屏也不挤正文。

### 加人 = 选角色（7 张花名册）
`app/group_chat.py` 的 `PRESETS`：`assistant` / `quote` / `drawing` / `coder` / `timekeeper` / `guide` / `grid`，
每个角色带 `role`（一句话职责）与 `skills`（能碰的工具）。

| key | 名字 | 技能 |
| --- | --- | --- |
| assistant | AI 助手 | 全部工具 |
| quote | 报价助手 | doc.read / doc.resume / file.read / files.search / compute.stats |
| drawing | 图纸小哥 | doc.read / doc.resume / file.read / files.search |
| coder | 编码代理 | code.edit / shell.run / git.status / file.read / files.search |
| timekeeper | 时间管家 | time.now |
| guide | 世界向导 | workspace.overview / world.list / world.locate / room.list / room.route / bldg.enter |
| grid | 算力调度 | workspace.overview / compute.stats / compute.board |

- `GET /api/group/presets`：花名册；
- `POST /api/group/groups/{gid}/members` 支持 `preset`（优先）或 `role`+`skills`；**preset 只管职责技能，名字可改**；
- 落库在 `chat_members.role / skills`（迁移 `085_member_roles.sql`），`skills` 为空 = 不设限。

### 技能墙：职责外的活推回去
`ai_copilot.respond_events(..., allow_tools=)` 会把计划里不在白名单的工具剔掉；
全被剔掉时回「这不在我的职责里：我只会 …，code.edit 这类活请找对应的同事。」并发 `{"type":"blocked"}`，
群聊层把它翻成 `blocked` 事件，气泡里能看到「被职责挡回」而不是假装答了。

### 测试
`tests/test_r54_roles.py`(6)：花名册目录、preset 落库、改名不改技能、技能墙拦截且不执行、白名单内放行、UI 断言。

## R55：@ 多个 AI 就并行跑

以前是队列：第一个成员吐完字，第二个才开始——挂着 3B 权重的成员慢慢说，另一个本来一句话就答完的也得干等。

- `post_stream(..., parallel=True)`：被 @ 到的成员各占一个线程，事件经同一个队列回到主生成器，
  按到达顺序交错吐出；`start` 全体先出，`end` 在各自结束时出，`done` 最后出。
- 事件本来就带 `member_id`，前端 `live[member_id]` 一个成员一个气泡，交错是安全的。
- 模型层仍是单实例串行（`ai_local` 里的 `lock`），所以「真的同时算」只发生在工具与组织阶段；
  换权重的成员仍会排队，但不会互相把字吐乱。要真正并行算，得给每个成员配独立进程，见 backlog。
- `parallel=False` 保留原来的串行路径（也是成员数为 1 时走的路径）。
- 一个成员抛异常只影响它自己：线程兜底发一条 delta 说明，其他成员照常说完。

测试：`tests/test_r55_parallel.py`(3)——两人同时跑（总耗时 < 单人的两倍）、delta 交错但按 member_id 分开、
关掉并行回到严格串行。

## R56：把群聊补到 IM 的基线（群管理 / 图片文件 / 实时 / 面对面）

参那篇「假如你来设计微信群聊」的骨架：群要有资料与公告、成员要有身份、消息要有类型、
新消息要能自己到别人屏幕上、拉人除了拉好友还有「当面输一个数字」的入口。
AI 成员没变——它还是「角色 + 技能」，只是现在跟人一样占一个成员位、能看见附件、能被 @。

### 群与成员
- `chat_groups` 增 `notice`（公告，显示在对话上方）、`owner_mid`（群主）、`join_code`（面对面口令）；
- `chat_members` 增 `rank`：`owner` / `admin` / `member`；建群者自动是群主，群主不能被改；
- `PATCH /api/group/groups/{gid}`：改群名 / 话题 / 公告（空群名 400，什么都不传 400）；
- `PATCH /api/group/groups/{gid}/members/{mid}/rank`：设 / 收回管理员（动群主 → 409 `owner_locked`）；
- 右栏分两页：**成员**（看职责、技能 chips、设管理员、移出群）、**群设置**（群名/话题/公告/口令）。

### 消息类型
- `group_messages` 增 `kind`（text/image/file）与 `media_json`；**二进制不进库**；
- `POST /api/group/groups/{gid}/upload`（multipart，20 MB 上限）→ 落 `~/.ai-workbench/group_media/<gid>/`，
  图片用 Pillow 生成缩略图（520 px 内）并回 `w/h/thumb_url`；坏图不拦，退化成文件；
- `GET /api/group/groups/{gid}/media/{name}`：只认本群目录，`../` 直接 404；
- 页面：输入框左边 🖼 / 📎，支持多选、**直接粘贴截图**；图片气泡点开看原图，文件气泡可下载；
  图片/文件不 @ 也照发（不会有 AI 抢答）。

### 实时
- `app/group_bus.py`：进程内发布订阅（一个群 = 一个主题），`publish` / `subscribe` 两个函数就是
  将来换 Redis/消息队列的那条缝；
- 每落一条消息、成员变动、群设置改动都广播；`GET /api/group/groups/{gid}/events` 用 SSE 推给页面
  （15 s 心跳），页面用 fetch + ReadableStream 读，断线重进群自动重订阅；
- 意义：两个标签页 / 两台机器看同一个群，别人发的消息会自己出现，不用刷新。

### 面对面建群
- `POST /api/group/groups/join`：同一个 4 位数字进同一个群；先来的建群并成为群主；
- `PATCH /api/group/groups/{gid}/join-code`：给已有群设 / 清口令；
- 名字重复自动加后缀（我 / 我2），不会撞 UNIQUE。

### 测试与截图
`tests/test_r56_im.py`(12)：群资料与群主、管理员与群主锁定、图片缩略与取回、路径穿越、文件消息、
空上传、消息广播、设置广播、同口令同群、口令设置与清除、events 首帧 hello、UI 断言、媒体越权。
截图：`docs/screenshots/r56-im-desktop.png`、`r56-im-image.png`（图片气泡）、`r56-im-mobile.png`（390×844）。

## R57：撤回、未读红点、@ 我

IM 里最容易被忽略、一缺就露馅的三件事：发错了要能收、别人发的没看要有红点、有人点你名要能看见。

### 撤回
- `POST /api/group/groups/{gid}/messages/{mid}/revoke`：本人 **2 分钟**内可撤；群主/管理员 **2 小时**内可撤别人的；
- 越权 403 `not_allowed`，超时 409 `revoke_too_late`，重复撤是幂等（回 `already`）；
- **不是删除，是留痕**：库里写 `revoked_at/revoked_by`，气泡变成虚线「撤回了一条消息」；
- 撤回后**不再进 AI 上下文**（`_context` 过滤 `revoked_at IS NULL`），也不计入未读；
- 广播一条 `message` 事件，别人页面上的那条就地变成「已撤回」。

### 未读与 @ 我
- `chat_members.last_read_id`：每个人读到哪；
- `POST /api/group/groups/{gid}/read`（`last_id` 只进不退，避免历史消息重新变未读）；
- `GET /api/group/groups/{gid}/unread` → `{unread, at_me}`：别人的消息才算未读，撤回了的不算，内容含 `@我` 的单独计数；
- 群列表每行带 `unread` / `at_me`：红点数字，`@` 过你的用橙色 `@3` 区分；
- 页面：进群、重绘、收到新消息都会把已读位置推到最新（400 ms 防抖，避免每帧都打接口）。

### 升级注意
老库里的历史消息一次性视为「已读」（否则一升级所有群都是 99+），这条 UPDATE 写在 `087_group_unread.sql` 末尾。

### 测试与截图
`tests/test_r57_unread.py`(11)：本人窗口内撤回、超时拒绝、群主撤他人、普通成员越权 403、撤回不进上下文、
未读只算别人/不算撤回、@我 单独计数、已读只进不退、列表带未读与 @、撤回广播、UI 断言。
截图：`docs/screenshots/r57-revoke-unread.png`（撤回虚线气泡）、`r57-unread-list.png`（橙色 @3 红点）。

## R58：群红包（一笔记得清的账）

微信群里最有辨识度的那件东西。**不是「贴一张卡片」，是一笔账**：发出去先扣钱，抢到才进账，
过期没抢完的退回去。所以钱全部用「分」存整数——用浮点存钱迟早差一分。

### 数据
- `chat_members.balance_cents`：每个人的钱包（新成员默认 100 元，演示用）；
- `group_redpackets`：`total_cents / count / remain_cents / remain_count / kind / blessing / expires_at / refunded_at`；
- `group_redpacket_claims`：`UNIQUE(rp_id, member_id)`——数据库这一层就挡住「同一个人抢两次」。
- 红包本身是一条 `kind='redpacket'` 的群消息，`media_json` 里只放 `rp_id`；
  **其余状态永远回表查**，所以别人抢了之后，所有人的卡片都是最新的（不用在消息里复制账本）。

### 规则
- 单个红包 ≤ 200 元，个数 1–100，每份至少 1 分；
- 拼手气用**二倍均值法**（1 分 ~ 剩余均值×2），最后一份拿剩下的；均分把余数分给前几份；
- 发起人**不能抢自己的**（409 `cannot_grab_own`）；
- 抢完 409 `redpacket_empty`，重复抢是幂等的（回 `already` + 原金额，不会进两次钱）；
- 24 小时没抢完：**懒结算**——下次有人打开/抢的时候把剩下的退回发起人（`refunded_at` 置位，幂等），
  不靠定时任务；
- 每一次发送/领取都广播一条 `redpacket` 事件（带最新 `state`），页面上的「剩 n 个」实时变。

### 接口
| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/group/groups/{gid}/redpackets` | 发红包（先扣钱包，再落一条群消息） |
| GET | `/api/group/groups/{gid}/redpackets/{rpid}` | 红包详情（顺手结算过期退款） |
| POST | `/api/group/groups/{gid}/redpackets/{rpid}/claim` | 抢 |
| GET | `/api/group/groups/{gid}/wallet` | 钱包：余额 / 发出 / 抢到 |
| POST | `/api/group/groups/{gid}/wallet/topup` | 充值（演示用，没接支付） |

### 页面
- 输入框左侧第三个按钮 **红** → 「发红包」弹层：钱包余额 + 一键充值、金额、个数、拼手气/均分、留言；
- 消息气泡是一张实色红包卡：祝福语、谁发的、拼手气或均分、几个；
  自己的红包显示「已领 n/m，等别人来抢」，别人的显示「剩 n 个 · 点击拆开」，抢完变灰；
- 点卡片开详情：每人抢到多少、已领几份、自己抢到的金额；能抢的才有「拆红包」按钮；
- 页面打开时把历史红包的最新状态回填一遍（`hydrateRp`），不然昨天的红包永远停在「剩 3 个」；
- 深链：`?gid=2&rp=<红包id>` 直接开详情，`&rpsend=1` 直接开「发红包」。

### 测试与截图
`tests/test_r58_redpacket.py`(12)：扣钱与消息落库、金额/个数上限、余额不足、
拼手气总量守恒、自己不能抢、重复抢幂等、均分余数、抢空、过期退款、广播、
充值、未知红包 404、页面元素齐全。
截图：`docs/screenshots/r58-redpacket.png`（两张红包卡）、`r58-redpacket-send.png`（发红包弹层 + 钱包）、
`r58-redpacket-detail.png`（详情：小李 ¥5.60，已领 1/3）、`r58-redpacket-mobile.png`（窄屏 500px）。

### 这轮顺手修的 UI bug
`composer` 的 `textarea` 没有 `min-width:0`，加了第三个按钮后窄屏下把整列撑宽，
导致「成员」「发送」被挤出屏幕——已修（窄屏另外收窄附件按钮、红包卡允许换行）。

---

## R59 群任务卡（R59）

把「一句话交代的事」变成群里有状态的卡片，AI 和人都能推动它，时间线留证据。

### 数据
`089_group_tasks.sql`：
- `group_tasks`：`title`、`brief`（要什么）、`owner_mid`、`status`(`todo|doing|blocked|done`)、
  `priority`(`low|normal|high|urgent`)、`due_at`、`created_by`。
- `group_task_events`：`kind`(`created|accepted|status|note|ask|reply`)、`text`、`member_id`、
  `message_id`（把群里那条消息当证据挂进来）。

### 业务规则
- 建卡同时往群里落一条 `kind='task'` 的消息（`media` 只带 `task_id`），群里立刻看到卡；
- 列表排序：进行中 → 待开始 → 卡住了 → 已完成（同档按截止时间、创建时间）；
- 「让 AI 接手」= `claim`：负责人改自己 + `todo→doing`，写一条 `accepted` 事件；
- 在群里接着说话带 `task_id` 时：落一条 `ask` 事件，AI 回答落库后自动挂 `reply` 证据，
  `todo` 自动推到 `doing`；这条链路只记一次人类消息（顺手修掉 R53 起 `/stream` 双写的 bug）；
- 「随手记」只进卡片时间线，不刷群；
- `sweep_status` 能生成「@负责人 任务《X》…做到哪一步了」的催办话术。

### 接口
| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/group/groups/{gid}/tasks` | 建卡（标题必填） |
| GET | `/api/group/groups/{gid}/tasks` | 列表（按状态排） |
| GET | `/api/group/groups/{gid}/tasks/{tid}` | 详情 + 时间线 |
| PATCH | `/api/group/groups/{gid}/tasks/{tid}` | 改状态/负责人/标题/优先级/截止 |
| POST | `/api/group/groups/{gid}/tasks/{tid}/claim` | 让 AI（或某人）接手 |
| POST | `/api/group/groups/{gid}/tasks/{tid}/notes` | 随手记（不进群） |
| GET | `/api/group/groups/{gid}/tasks/{tid}/prompt` | 生成催办/提示话术 |

### 页面
- 顶栏多一个「任务」按钮，右栏三页签：成员 / 任务 / 群设置，标题跟着变（`成员 · n`、`任务 · n`）；
- 右栏任务页签列出所有卡 + 「＋ 新建任务卡」；
- 群里的卡：标题、状态胶囊（待开始/进行中/卡住了/已完成）、负责人、`n 条记录`、`要 周五 · 急`、最后一条事件；
- 点卡开详情：四个状态按钮 + 「让 AI 接手」+ 时间线（几点谁做了什么）+ 随手记 + 「在群里接着说」；
- 选了某张卡再说话，输入框上方出现「正在为任务《X》说话」，这条消息自动挂到该卡；
- 深链：`?gid=2&task=<id>` 开详情，`&panel=task` 右栏直接开任务页签。

### 测试与截图
`tests/test_r59_tasks.py`(13)：建卡落消息、标题必填、排序、状态流转与非法状态、
claim 推 doing、note 不发群、带 task_id 的流式提问记 ask 并推 doing、
`/stream` 不重复落人类消息（R53 回归）、reply 挂证据、404、广播、prompt 文案、页面元素齐全。
全量 518 passed。

截图：`docs/screenshots/r59-task-card.png`（两张卡：进行中 / AI 助手 / 4 条记录 / 要 周五 · 急）、
`r59-task-panel.png`（右栏任务页签 + 新建）、`r59-task-detail.png`（状态按钮 + 时间线 + 随手记）、
`r59-task-mobile.png`（窄屏 500px）。


---

## R60 群消息搜索 + 待办我

### 为什么不用 FTS5
群聊是短句，「孔位」「夹具」这种两字词才是真实查询。FTS5 的 `trigram` 分词要求查询 ≥3 字，
`unicode61` 又会把整句中文当一个词——两条路都搜不到。所以走 `LIKE` 子串匹配 + 转义通配符：
群消息量级下（一个群几千条）扫描是毫秒级，行为确定、没有分词词典要维护。真到百万级再换索引不迟。

### 搜索（`app/group_search.py · search`）
- `q` 空 ＝ 最近的 n 条（搜索框清空还能当消息列表用）；
- 过滤：`gid` / `mid`（谁说的）/ `kind`（text·image·file·task·redpacket）/ `since` / `until`（按天，含当天）/
  `task_id`（只看挂在这张任务卡上的消息：卡片本身 `media_json.task_id`，或时间线里 `message_id` 证据）；
- 撤回的消息不出现；`%` `_` `\` 当字面量，搜 `45%` 不会把整库翻出来；
- 命中返回带上下文的片段（前 30 后 50 字，首尾 `…`），前端用自己的关键词做 `<mark>` 高亮；
- 返回 `total`（总数）+ 一页 `hits`（默认 40，倒序）。

### 点结果跳过去
`GET /api/group/groups/{gid}?around=<message_id>` 只载入那条前后一段（前 120 + 后 180）。
页面拿到后停在那条、加 15 秒高亮，顶部出现「正在看历史片段 / 回到最新」条；
点「回到最新」重新按默认载入并滚到底。
顺手修掉的旧 bug：`group_detail` 以前是 `ORDER BY id LIMIT 300`（**最早** 300 条），
群聊超过 300 条以后新消息永远刷不出来——现在默认取最近 300 条。

### 待办我（`inbox`）
- 任务：负责人是我的、或我建的但没人接（`mine_kind: owner | unassigned`），只要 `todo/doing/blocked`；
  排序 进行中 → 卡住了 → 待开始，急的靠前；
- 点了我的名：最近 @我 的消息（每群最多 10 条），带 `unread` 标记（`id > last_read_id`）；
  读过的仍留在列表里方便回看，但**不计入角标**；
- 角标 `count = 我负责的任务数 + 未读 @我 数`；点任务直接进群开卡，点消息直接跳到那句话。

### 接口
| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/group/search` | `q/gid/mid/kind/since/until/task_id/limit/offset` |
| GET | `/api/group/inbox` | 待办我（任务 + @我） |
| GET | `/api/group/groups/{gid}?around=` | 只载入某条周围的历史片段 |

### 页面
- 左栏顶部搜索框（Ctrl/⌘+K 也能唤起）→ 弹层里输入，结果按「群名 · 谁 · 时间」+ 片段列出，关键词高亮；
- 「＋ 新建群」下面一排：面对面建群 + **待办我**（左上角红角标 = 我欠着的数量）；
- 深链：`?s=孔位` 直接搜、`?inbox=1` 直接开待办我、`&goto=<消息id>` 直接跳到某句。

### 测试与截图
`tests/test_r60_search.py`(14)：命中与片段、两字中文、通配符转义、按群/按人过滤、撤回不出现、
空 q 给最近、按任务证据过滤、`around` 窗口边界、默认最近 300（旧 bug 回归）、
我负责的任务 / 没人接也算我、完成后消失、@我未读标记与角标口径、自己 @ 自己不算、页面元素齐全。
全量 532 passed。

截图：`docs/screenshots/r60-search.png`（搜「孔位」3 条，任务卡与 @我 都在内）、
`r60-jump.png`（跳到那句并高亮）、`r60-inbox.png`（我负责 2 张卡 + 未读 @我）、
`r60-search-mobile.png`（窄屏 500px）。

## R61：AI 成员完整设置 / 语音视频 / 群二维码 / 长对话摘要

这一轮补的是「微信里最常用、群里最缺」的四件事，都在同一套三栏壳里，没有新开页面。

### 1. 每个 AI 成员都能配（模型 · 角色 · 功能）
成员列表点 AI 那行的「设置」→ `#dlgProfile`：名字、岗位 role、人设 persona、模型下拉（来自本机 `ai_local.list_models()`）、
长度 max_tokens(32–2048)、温度 temperature(0–1.5，滑杆)、技能多选 chips（来自 `SKILLS` 目录）。
改了立即生效：`persona`+`role` 拼进 `_prompt` 的「你是谁」，`model` 同步写 `ai_sessions.model`，`temperature/max_tokens` 透传到
`ai_copilot.respond_events` 的 deep 分支。非法值一律 400（`name_required`/`bad_skills`/`model_not_found`/`bad_temperature`/`bad_max_tokens`/`nothing_to_update`），
非 AI 成员 404 —— 人没有「用哪个模型」这回事。

### 2. 语音与视频消息
输入框左侧「语」录音（`MediaRecorder`，优先 `audio/webm;codecs=opus`，退化 `audio/mp4`；`blob<1200B` 判为空录音丢弃）、
「影」选视频。上传走同一端点 `?kind=voice|video`，`group_media` 按 hint 优先、后缀兜底判类型，上限 60MB；
气泡里语音是 `<audio>`+秒数，视频是 `<video>`。

### 3. 群二维码
群设置 →「群二维码」→ `#dlgQR`：segno 生成的 SVG（深色 `#eaf1ff` 配蓝黑底、无白边），内容是
`{base}/hud/group.html?join=<4位口令>`；页面收到 `?join=` 直接弹出面对面进群弹层并填好口令。

### 4. 长对话滚动摘要
`app/group_summary.py`：满 40 条触发、每批压 60 条、保留头 12 条、单条纪要 ≤400 字；优先本机模型压缩，失败回落抽取式（按人挑句，不编造）。
`upto_msg_id` 滚动推进，同一段不重复压；摘要以「更早的群聊纪要（已经聊过的，不要重复问）」进提示词——这是长群不丢上下文又不炸 token 的做法。

### 端点
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/group/groups/{gid}/members/{mid}/profile` | 读 AI 成员设置（含可选模型、技能目录） |
| PATCH | `/api/group/groups/{gid}/members/{mid}/profile` | 改名字/岗位/人设/技能/模型/温度/长度 |
| GET | `/api/group/groups/{gid}/summary` | 最新群纪要 |
| POST | `/api/group/groups/{gid}/summarize` | 立刻压一次（可 `use_model:false`） |
| GET | `/api/group/groups/{gid}/qrcode?base=` | 群二维码 SVG + 口令 + 目标链接 |

### 三端
- PC（>1180）：三栏，左群列表 / 中对话 / 右成员或任务；
- 平板（901–1180）：左栏 214、右栏 300，气泡更宽；
- 手机（≤560）：列表与对话互斥（选群即进对话，左上「☰」回列表），气泡 94%，附件按钮保留「图/件/语/影/红」文字，不用 emoji。

### 测试与截图
`tests/test_r61_im_plus.py`(13)：设置默认值与全字段更新、五类非法值、人非 AI 404、persona 进提示词、
摘要 build 与不重复压、maybe 阈值、纪要进上下文、摘要 API、语音/视频类型判定（含「同为 webm 给 hint 就以 hint 为准」）、
语音消息往返、二维码带口令、`respond_events` 签名、页面 token 齐全。**全量 545 passed**。

