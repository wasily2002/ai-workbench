# R88 报告：撤回中继（把"可达性"从拓扑里解耦）+ 新鲜度/时钟参数 + 投递即唤醒

日期：2026-12-23　工作区：`D:\wasily-work\ai-workbench`　基线：R87 `a9257cb`

## 0. 一句话

R87 证明了"签名在别人机器上仍然算数"，但它有一个没写进任何一节的前提——**我能找到你**。
R88 把这个前提补上：撤回事件可以只经由一个**哑管道中继**传递，两端都只出站，于是
NAT 后面的节点也能在 **105.5 ms** 内拿到别人的撤回，而中继即便被完全接管也伪造不了
"谁撤回了什么"。

## 1. 为什么必须做（问题陈述）

R84–R87 的投递全是 push：发件方直接 POST 到订阅者回调。实测漂亮，但要求：

1. 收件方有公网入站（家用机/办公机在 NAT 后，没有）；
2. 云侧放行端口（要运维与安全审批）；
3. R87 实测就是**双向都不通**：本机 NAT + 云侧未放行 + 云出口被代理拦。

因此"跨机撤回"只能做到文件搬运（bundle）。搬运可以证明正确性，不能证明时效性。
R88 换方向：发件方 publish 到中继，收件方对中继 long-poll。**两端都只出站**，NAT 对出站
友好，这条路在拓扑上是通的；中继可以放在任何一端能访问的地方。

## 2. 做了什么

| 文件 | 变更 | 要点 |
| --- | --- | --- |
| `app/migrations/103_relay.sql` | 新建 | `relay_events(seq PK AUTOINCREMENT, from_did, link_id, ref, payload_json, created_at)` + `UNIQUE(ref)` + `relay_cursor(id=1, seq)` |
| `app/revrelay.py` | 新建 | 中继侧 `publish/fetch/head/prune/stats`；收件方侧 `cursor_get/set`、`poll_once`、`publish_to`、`apply_batch`、`poll_forever`、`start_worker/stop_worker`；同进程唤醒 `notify()/wait_change()`；`relay_callback()` |
| `app/revrelay_api.py` | 新建 | `POST /api/revrelay/publish`（`{event}` 或 `{events:[…]}`，>128 → 413）、`GET /api/revrelay/poll`（async 长轮询）、`GET /api/revrelay/stats`（含 `relay_url`/`role`/`cursor`） |
| `app/auth_middleware.py` | 改 | 白名单加 `/api/revrelay/`（机器对机器，门槛在下游验签） |
| `app/main.py` | 改 | lifespan 起停 `revrelay.start_worker()`（无 `RELAY_URL` 则不起） |
| `app/entity.py` | 改 | `verify_receipt(..., max_age=None, skew=0)`：`expired`（签发方承诺 + skew）与 `stale`（收件方口径）分离，返回 `age_s/late_s/max_age` |
| `app/entity_api.py` | 改 | `ReceiptBody.max_age/skew` 透传；新增 `GET /api/entity/links/{id}/revocation-envelope`（取原始签名信封） |
| `app/revpush.py` | 改 | 配置了 `RELAY_URL` 时中继是**额外订阅者**（复用投递队列的重试/退避/批量/令牌桶）；`enqueue` 入队即 `wake()`，投递线程不再白等 1 s |
| `hud/entity.html` | 改 | 「撤回中继」区块：角色标签（未接入/中继客户端/本机是中继）、中继地址、游标、本地中继表条数 |
| `tests/test_r88_relay.py` | 新建 | 7 条守卫 |
| `scripts/r88_relay.py` | 新建 | 三进程实测（relay + A + B/B2 对照） |
| `eval/results/r88-relay.json` | 新建 | 实测数字 |
| `docs/screenshots/r88-relay.png` | 新建 | 意识体页中继面板 |

### 2.1 中继的信任面（为什么"不验签"是对的）

中继不持私钥、不重签、不改字段、按 `ref = from_did:link_id` 去重。收件方拿到后仍走
`entity.ingest_revocation()` 验签。所以中继被接管的上限是**多发垃圾 / 少发**，
做不到"让某人看起来撤回了他没撤的东西"。这与观测准入公理一致：**谁说的由签名决定，
不由介质决定**。实测 P5 就是这一条的判据——伪造签名的信封中继照收（它只排队），
到 B 处判 `bad`，不落库。

### 2.2 三个"不许"（都是 R86 那个真 bug 的延伸）

1. **长轮询不许占写事务**：每次试探新开连接、只读、立刻结束；
2. **去重按 ref**：重复 publish 只占一个 `seq`；
3. **游标单调**：中继只知道"你读到哪了"，学不到"谁订阅了谁"。

### 2.3 两个时延来源，都在本轮被削掉

- **服务端**：原来 poll 每 0.15 s 自己探一次库——这其实是"服务端替客户端轮询"，
  睡多久就有多久的下限。改成 `threading.Condition` 计数器：同进程 `publish` 立刻
  `notify_all`，挂着的 poll 毫秒级返回；跨 worker 部署没有通知，就退回 0.15 s 粒度
  （只慢一点，不影响正确性）。
- **客户端**：`push_jobs` 的投递线程原本固定 `WORKER_INTERVAL=1.0 s` 睡一轮，
  所以"撤回 → 出发"平均白等 500 ms。改成入队 `wake()`：有活儿立刻跑，没活儿才睡满。

两处合起来把端到端从 630 ms 压到 105 ms。

## 3. 实测（`scripts/r88_relay.py`，三进程 + 三工作区）

角色：`relay`（只有中继表，无私钥）、`a`（撤回方，`RELAY_URL` 指向 relay，订阅者回调
故意写成**关着的端口**）、`b`（收件方，只出站）、`b2`（同 b，但 `RELAY_WAIT=0` → 退化成短轮询）。

| 指标 | 值 |
| --- | --- |
| `revoke` 入队耗时 | 21.9 ms |
| **链路 A→中继→B 端到端** | **105.5 ms** |
| 对照：短轮询（`RELAY_WAIT=0`） | 302.9 ms |
| 直连推送证据 | 回调 `URLError`，`attempts=1`（P1） |
| 中继去重 | 同一信封二次 publish → `dup=true`，`seq` 不变 |
| 中继事件数 / head | 2 / 2（真实事件 1 + 后面注入的伪造 1） |
| 伪造签名 | 中继接受、B 不落库（`landed_on_b=false`） |
| 无签名信封 | 422 `unsigned` |
| B 游标 vs 中继 head | 追平（P6） |

六条判据全 `true`：`P1` 直连确实失败、`P2` 中继送到、`P3` 长轮询快于轮询、`P4` 去重、
`P5` 伪造被丢、`P6` 游标一致。

> 说明：这是**本机三进程**，网络是 loopback，所以 105 ms 里没有跨城 RTT。跨城 RTT
> 仍然没有数据（R87 已写明是拓扑问题），R88 只解决了"可达"，没有伪装成"低时延"。

## 4. 新鲜度与时钟（`max_age` / `skew`）

R87 留下的边界是"新鲜度不可搬"：TTL 60 s 的凭证搬 48 s 到岸只是运气。R88 把这件事
拆成两个**不同主体**的规则，不再混用：

- `expired`：**签发方**承诺（`expires_at`），`skew` 只是容错（允许对端时钟慢 5 s）；
- `stale`：**收件方**口径（`max_age`），我自己只认 5 s 内的凭证，与签发方给多久无关。

默认 `max_age=None, skew=0` → 行为与 R87 逐字节一致（不改变既有调用方语义）。
测试里两条都真跑：`expires_at` 已过 5 s，`skew=0` 判 `expired`、`skew=10` 放行；
改字段仍 `digest_mismatch`（放宽容错不许放宽签名）。

## 5. 界面

`hud/entity.html` 新增「撤回中继（NAT 后面也能收到）」区块：一段话解释方向反转与信任面，
一个角色标签（未接入 / 中继客户端 / 本机是中继 / 中继+客户端），中继地址与游标、
本地中继表条数。截图 `docs/screenshots/r88-relay.png`：队列 `4 待投 · 3 已投 · 1 失败`、
两个订阅者其中一个是 `did:wb:peer-behind-nat` 推送失败（正是设计要复现的情形）、
中继 `http://127.0.0.1:8021`、游标 4。

## 6. 本轮自检（找出并修掉的问题）

1. **测试假设 `seq` 从 1 起** —— `AUTOINCREMENT` 在 `DELETE` 后不回退。改成断言
   "游标走到 head"这个语义，而不是绝对值。
2. **线程 + `TestClient` 测不出长轮询** —— `TestClient` 同步阻塞。改成在同一个
   事件循环里 `asyncio.create_task(get_poll(...))` + 主流程写库，5 次里 5 次在
   <1 s 内被唤醒。
3. **试验脚本复用旧工作区** → 上一轮的 `foreign_revocations` 让"8.3 ms 到达"变成假数。
   每个节点启动前 `rmtree` 工作区。
4. **两个收件方串行计时** → 先测的把时间吃掉，后测的显得更快。改成 `threading.Event`
   同时起跑，各自从同一时刻计 0。
5. **服务端 sleep 轮询 + 客户端 1 s 睡** → 端到端 630 ms。改为条件变量唤醒 + 入队唤醒，
   105 ms。
6. **HUD 把 publish URL 整条显示** → 只显示 base，避免一屏长 URL。
7. **`role` 判定写成了嵌套三元** → 改成直白的三分支，避免"中继客户端显示成中继"。

## 7. 测试与回归

- 新增 `tests/test_r88_relay.py`：7 passed。
- 全量：**835 passed**（R87 基线 828 + 7），耗时 4 分 24 秒。
- 受影响回归（R85/R86/R87/R88）：26 passed。
- JS：`node --test tests/js/visibility.test.mjs` → 4 pass。

## 8. 已知边界（不粉饰）

1. 中继是**可用性单点**：它挂了，NAT 后面的节点就收不到。缓解是"多中继 + 各自保留
   游标"（未做）；语义上不丢——收件方也可以回源拉 `/{did}/revocations?since_seq=`。
2. 中继**能看到元数据**（谁在什么时候发了多大一条）。它看不到内容以外的信任判断，
   但"某 DID 有活动"是可见的。要更强隐私需要盲签名/密封信封（未做）。
3. 同进程唤醒只在单 worker 下是毫秒级；`uvicorn --workers N` 时退回 150 ms 粒度。
4. 跨城 RTT 仍无数据；本轮数字不能外推成"跨城 105 ms"。
5. 令牌桶/死信/中继阈值仍是首轮猜测 + 单次实测，没有敏感性扫描。

## 9. 下一轮（R89）建议，按性价比排序

1. **多中继 + 故障切换**（`RELAY_URLS` 逗号列表，轮询/竞速取先到）：把"单点"变成
   "任一可达即可"，并用一次实测给出"主中继挂掉后多久切过去"。
2. **时间窗合并（`REVPUSH_WINDOW`）**：同一 ref 在 200 ms 内多次入队合并成一条，
   把"撤回风暴"时的边数压下来——R86 已有批量合并，但那是同回调多条事件，
   这次是同一事件多条路径。
3. **3D 侧"按目标拉描述"**：现在 HUD 靠轮询整表；改成观察者进入视野时按 did 拉一次
   描述，退出即释放——这是"见到就存在"在工程上的另一半（不看见就不传输）。
4. **语义层换检索专用编码器**（本地小模型/离线蒸馏）：R78/R80 已否决在线方案，
   下一步应当是本机离线可用的蒸馏小模型，且必须先量命中率与延迟再决定是否开。
5. **论文形态确认**：现在是中文技术报告/预印本（v2.3 / 49 页）。投稿形态
   （语言 / 会议或期刊 / 篇幅）一直没定，需要一次明确选择。

## 10. 论文（v2.3）

新增 §6.14「可达性：中继把『能找到你』从拓扑里解耦」，原 §6.14 顺延 §6.15；摘要、
v2.3 说明段、E6 状态、§9 路线同步更新。`docs/R75_PAPER_silicon-carbon-cognition.{md,docx,pdf}`
已重出，PDF **49 页**（v2.2 为 46 页）。
