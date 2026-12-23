# R87 报告：跨机可移植性（密码学层）与投递速率边界

> 一句话：前七轮的"跨节点"全部发生在同一台机器上。本轮把签发与验签拆到**两台不同 OS / CPU / Python 的机器**上，证明"签出来的东西在别人机器上仍然算数"，并把"异地直连不通"如实记成负结果；同时把投递层最后两笔自认的债（无速率上限、死信无限重生）还掉。

## 1 自检：这一轮真正的问题

| # | 发现 | 证据（本轮实测） |
| --- | --- | --- |
| 1 | **"跨机"从未被验证过** | R82–R86 所有节点都是同一台 Windows 主机上的不同端口/工作区/密钥。ECDSA、字节序、JSON、时钟都可能因平台而异，但从未离开过 127.0.0.1 |
| 2 | 异地直连不通，且**双向**都不通 | 本机在 NAT 后；云侧入站未放行；云主机出口还被代理拦成 `upstream connect error`（`curl ifconfig.me`） |
| 3 | `CONCURRENCY` 管不住**速率** | 8 个并发位配 0.2 s 回调，一秒照样打 40 个连接——并发位保护自己，不保护对端 |
| 4 | 死信**无限重生** | R86 的 `revive_failed` 只看冷却时间：永久死边每 300 s 复活一次、失败一次，永久空转还吃 `FANOUT` 预算 |
| 5 | `revive` 只能**全量**复位 | 排障时想放出某一条，只能把整张表的死信都吵醒 |

第 1、2 条一起决定了本轮的方法：**把"跨机"从传输层挪到密码学层来测**，并明确写出"传输手段是文件"这件事，而不是假装 HTTP 打通了。

## 2 跨机可移植性：怎么测、测出了什么

### 2.1 两台机器

| | 签发侧（B） | 验签侧（A） |
| --- | --- | --- |
| 平台 | Linux 6.6.95 `x86_64`（云主机，2 vCPU / 3 GB） | Windows 11 `AMD64`（8 逻辑核） |
| Python | 3.12.11 | 3.12.10 |
| 节点 DID | `did:wb:fwlp4v69l9BzB2RjWD-NKx` | `nodeR87Local` |

迁移到 101 全量执行、依赖只装最小集（fastapi / uvicorn / pydantic / cryptography / jieba），**没有装 torch / rapidocr / llama-cpp**——意识体与撤回这条链本来就不该依赖它们。

### 2.2 五个判据

`scripts/r87_cross_machine.py` 的两个角色（`owner` / `verifier`）把一次搬运写成可复现的五步：纯签名校验 → 完整 `verify_receipt` → 篡改对照 → 以 B 为信任根入库撤回 → 同一份凭证必须转死。

| 判据 | 结果 |
| --- | --- |
| `signature_portable` | **true** · 冷启 10.285 ms（含 EC 公钥导入） |
| `strict_verify_explained` | **true** · `valid`，热态 0.216 ms，凭证年龄 48 s / TTL 60 s |
| `tamper_rejected` | **true** · 改一个 `capabilities` 元素 → `digest_mismatch` |
| `revocation_ingested` | **true** · `key_source=explicit`、0.919 ms、`new=true` |
| `receipt_died_on_foreign_node` | **true** · `revoked_ids=[1]` → 原因 `revoked`（不是 `bad_signature`） |

签发侧 observe 中位数 **20.222 ms**（19.812–21.031，5 次），与本地 dict 路径同量级——异地签发的额外成本在 HTTP，不在签名。

### 2.3 三条边界（写进论文，不许糊过去）

1. **新鲜度不可搬**：`expires_at - issued_at = 60 s`。本轮 48 s 到岸属于运气；任何超过 60 s 的通道都会得到 `expired`。推论：非实时通道必须"重新签发"；实时通道要带 `max_age` 与时钟偏差容忍；"存在过"应交给账本事件表达，而不是把 TTL 无限拉长。
2. **直连不可达**：这是拓扑，不是协议。R88 用中继解决，届时才有跨城 RTT。
3. **信任根仍需人给**：`ingest` 不传 trust 表时采信信封自带公钥并标 `self_declared`——跨机之后，"有签名"与"这是谁"仍然是两件事。

## 3 投递速率与自愈边界

### 3.1 令牌桶（速率）与并发位（同时数）分离

`REVPUSH_RATE`（次/s，默认 **0 = 不限速**）+ `REVPUSH_BURST`（默认 8）。默认值与 R86 逐字节一致——限速是显式打开的。

24 条独立边，并发位全开（=8）：

| 速率 | 排空 | 实测吞吐 | 累计等待 | 在飞峰值 |
| --- | --- | --- | --- | --- |
| 不限速 | 703.7 ms | 34.1 边/s | 0 ms | 8 |
| 8 /s | **2 521.6 ms** | 9.5 边/s | 16 388 ms | 4 |
| 40 /s | 507.7 ms | 47.3 边/s | 3 313 ms | 4 |

8/s 与理论 `24/8 = 3 s`（预存令牌后 2.5 s）吻合；40/s 看似"超速"是 `burst=4` 的预存量摊进 0.5 s 窗口——**突发额度是限速参数的一部分**，但也说明单看"平均吞吐"会误读限速。

### 3.2 并发位真的封顶

12 条各 50 ms 的慢边：

| 并发位 | 排空 | 理论下界 | 在飞峰值 |
| --- | --- | --- | --- |
| 1 | 746.2 ms | 600 ms | 1 |
| 4 | 169.0 ms | 150 ms | 4 |
| 8 | 119.1 ms | 75 ms | 8 |

在飞峰值严格等于并发位；1→4 接近线性，4→8 只再降 30%（12 条边在 4 路时只剩 3 轮）。8 是"再往上收益不足而 fd/连接风险上升"的拐点附近——这就是默认值的理由。

### 3.3 死信上限与定向复位

迁移 `102_push_jobs_revive.sql`：`push_jobs.revive_count` + `(ref, status)` 索引。`revive_failed(conn, older_than, max_revives, ref)` 同事务两步：先判死、再复活；`POST /revocations/revive` 增加 `max_revives` 与 `ref`。

cap=2 三轮实测：复活 1（count=1）→ 复活 1（count=2）→ **复活 0、`dead`**，`dead_count=1`，后续任何一轮不再捞起。定向复位实测：两条 failed，`ref=did:wb:e:target-a:1` 只放出这一条，另一条仍是 `failed`。

### 3.4 界面

「撤回广播 / 订阅」队列行现在读作 `11 待投 · 15 已投 · 0 失败 · 4 判死`（有 dead 才显示、标警告色），限速开启时追加 `· 限速 N/s`；「重投死信」的结果行会说明"判死 N 条（复活次数用尽，需定向复位）"。

截图 `docs/screenshots/r87-backpressure-queue.png` 是**真实状态**：一个关掉的端口负责失败、`max_revives=0` 把失败直接判死、一个本地是否应答的端口负责成功，全部走真实 API 与真实 HTTP。

## 4 代码与守卫

- `app/revpush.py`：`_Bucket`（令牌、`take()`、`enter/leave`、`stats()`、`reset()`）、`_send()`、`revive_failed(max_revives, ref)`、`dead_count()`。
- `app/entity_api.py`：`GET /revocations/queue` 增 `dead` 与 `stats`（job 行增 `revive_count`）、`POST /revocations/revive` 增 `max_revives` / `ref`。
- `app/migrations/102_push_jobs_revive.sql`。
- `scripts/r87_cross_machine.py`（owner / verifier）、`scripts/r87_backpressure.py`（速率 / 并发 / 死信三扫）。
- `tests/test_r87_backpressure.py` 7 条：限速生效、`RATE=0` 与上一版一致、在飞峰值不超并发位、上限判死、`revive_count` 递增到限、`ref` 定向、队列端点暴露 `dead`/`stats`。
- 全量：**828 passed**（R86 的 821 + 7）。

## 5 本轮踩到的坑

1. **`app` 不在 `sys.path`**：脚本从 `scripts/` 启动，`sys.path[0]` 是 `scripts/`，两台机器都要显式 `PYTHONPATH`。
2. **`verify_receipt` 返回 `ok` 不是 `valid`**：第一版按记忆写了 `valid`，判据全部读空——跨机验签的第一版是"自己骗自己"。
3. **测试里的 6 条 job 合并成了一条边**：同一个回调 URL 会按回调分组，量到的是 1 次握手而不是 6 条边；`?e=N` 让每条成为独立边后才测出限速。
4. **`inflight_peak` 是进程级水位**：不 `reset()` 就会读到上一个用例的峰值（5 > 3 的假失败）。
5. **主库没跑 102 迁移**：界面点「重投死信」→ 500 `no such column: revive_count`——迁移必须显式跑，`main.py` 不在启动时迁移这条老规矩又咬了一次。

## 6 下一轮建议（R88）

1. **中继打通异地**：只转发签名字节、不出让私钥、不改信封的 relay，把本轮"密码学可搬"补成"时延可测"（跨城 RTT P50/P95）。
2. **时钟偏差容忍 + `max_age`**：把 §2.3 第 1 条的推论写成参数，配 skew 扫描（0/1/5/30 s）。
3. **时间窗合并**：`REVPUSH_WINDOW=50ms`，稀疏与密集两种事件率对照。
4. **令牌桶自适应**：按对端 429 / 超时率回压 `RATE`，测收敛时间与震荡。
5. **换检索专用编码器**（bge/gte 小模型量级）——索引已与模型绑定，重编一次即替换。
6. **3D 侧"按目标拉描述"**：几何门目前只是渲染剔除，还没有成为请求门。

**遗留（事实陈述）**：跨城 RTT、时间窗合并、令牌桶自适应、时钟偏差容忍四项未做；`max_revives` / `RATE` / `BURST` 是一次实测的默认值，没做敏感性扫描；`dead` 目前只有"定向复位"一条出路，没有自动归档清理。
