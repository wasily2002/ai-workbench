# R85 报告：撤回的异步投递与多跳传播

> 本轮主题：把 R84 自己写下的两笔债还掉——**撤链不该等网络**，**撤回应该能穿过陌生中继**。
> 一句话结论：撤链响应 145 ms → 33–57 ms；B 撤链后，从未联系过 B 的 C 也知道了，且它判断的是 **B 的签名**，不是 A 的转述。

## 1 自检发现的问题（R84 留下的）

| # | 问题 | 后果 | 本轮处理 |
|---|---|---|---|
| 1 | 撤链接口同步推送 | 订阅者多时被最慢的那个拖住；离线订阅者当次失败 | 投递搬进 `push_jobs` 队列，后台线程扫 |
| 2 | 推送失败即丢 | 对端只是短暂离线，就永久不知道 | 5 s×attempts 退避，5 次后判 `failed` 并留 `last_error` |
| 3 | 只走一跳 | C 只认识 A、A 认识 B 时，C 永远不知道 | 收到事件的一方首次落库后转发上游原始信封 |
| 4 | 重复事件可能反复扩散 | 订阅图有环时指数放大 | `ingest` 返回 `new`，非首次一律 `forwarded = 0` |
| 5 | 队列不可观测 | 出问题只能翻日志 | `GET /revocations/queue` + `POST /revocations/drain` + 界面计数与「立即投递」 |
| 6 | 跨节点同名 `link_id` 会互相覆盖 | A 的 #7 盖掉 B 的 #7 | `ref = from_did:link_id`，单测锁死 |

## 2 实现

### 2.1 队列（`app/migrations/101_push_jobs.sql` + `app/revpush.py`）

```sql
CREATE TABLE push_jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ref TEXT NOT NULL,               -- from_did:link_id
  callback TEXT NOT NULL,
  payload_json TEXT NOT NULL,      -- 完整签名信封
  attempts INTEGER DEFAULT 0,
  max_attempts INTEGER DEFAULT 5,
  next_at TEXT,                    -- 到点了才投
  status TEXT DEFAULT 'pending',   -- pending|done|failed
  last_error TEXT, created_at, updated_at
);
```

`enqueue()` 先查同 `(ref, callback)` 是否已有 pending/done；有就不重复入队（重试不堆积）。
`drain()` 取 `status='pending' AND next_at <= now` 的 20 条逐条 POST：成功置 `done` 并回写订阅者 `last_push_ok=1`，失败 `attempts+1`、`next_at = now + 5s×attempts`、到上限置 `failed`。
`drain_forever(stop)` 由 `start_worker()` 在 FastAPI lifespan 里拉起（线程名 `revpush-worker`，幂等），`stop_worker()` 在 shutdown 停。

周期由 `REVPUSH_INTERVAL`（默认 1.0 s）、超时由 `REVPUSH_TIMEOUT`（默认 1.5 s）控制。

### 2.2 撤链只剩两件事

`entity.push_revocation()` 改成只 `enqueue`，返回 `{"queued": n}`；API 把结果并进响应。撤回结论在入队**之前**就已落账——投递失败不影响"这条链死了"，这是 R83 定下的原则，本轮只是把它推到异步。

### 2.3 多跳：转发原始信封

```python
# entity_api.post_revocation_event
out = entity.ingest_revocation(conn, body.event)   # 返回带 "new"
if out.get("new"):
    out["forwarded"] = revpush.gossip(conn, body.event)  # 转发上游原信封
```

关键选择：**不重签**。若中继重签，C 收到的是" A 说 B 说撤了"，结论依赖信任传递；转发原信封，C 拿到的是 B 的签名与 B 的 JWK 来源，只需一次独立验签，**A 可信与否与结论无关**。前者是信任链，后者是证据链；§3.1 的观测准入公理要求"判定由接收方独立完成"，只有后者满足。

扩散边界用去重代替 TTL/跳数：首次才转发，环在第二圈被 `new=False` 掐掉。

## 3 实测

### 3.1 三进程（`scripts/r85_gossip.py`，`eval/results/r85-gossip.json`）

A 8010 / B 8011 / C 8012，各自独立工作区（`D:\tmp-wb\nodeB`、`nodeC`）、独立数据库、独立落盘密钥。
订阅图 **B → A → C**（C 从不登记 B）。B 拥有实体并 link 给 B 上的观察者，观察者取 `ttl=600` 凭证；撤前 C 手里那份凭证是 `valid`。

| 观测点 | 结果 |
|---|---|
| 撤链接口返回 | **33.8 / 57.0 ms**（两次运行），`queued=1` |
| A 收到 | 535 ms，`source = did:wb:mt3bncSS…`（B） |
| C 收到 | **1 241 ms**，`source 仍是 B 的 DID` |
| C 验活 撤前 | `ok=True, reason=valid` |
| C 验活 撤后 | `ok=False, reason=revoked`，`link.status=unknown_link` |

1.24 s 里两跳各含一次 worker 轮询（0.5 s 周期），网络 + 验签本身在百毫秒量级；周期压到 0.2 s 理论可进 0.6 s。
`unknown_link` 值得记一笔：C 并不知道这条链的来龙去脉，它只知道"曾经有效，现在被签名方否定了"——这恰好是存在性契约能给的全部信息。

### 3.2 守卫测试

`tests/test_r85_gossip.py` 6 条（新增），`tests/test_r84_push.py` 8 条（改为"入队 + 手动 drain"口径），全绿：

- 撤链返回不等不可达订阅者（< 500 ms 且 `queued ≥ 1`）；
- drain 成功置 `done`、回写 `last_push_ok=1`、回调真的收到；
- 失败退避到 `failed` 且留 `last_error`，同时 `verify-live` 仍判 `revoked`（失败不改结论）；
- 转发的是上游原始信封（`signer` 与 `message` 逐字节相同），重复 ingest `new=False, forwarded=0`；
- `(ref, callback)` 不重复入队；两个节点同名 `link_id` 各自成行。

### 3.3 界面

`hud/entity.html` 的「撤回广播 / 订阅」区新增队列计数行（`N 待投 · M 已投 · K 失败`）与「立即投递」按钮，排障不必翻日志。截图：`docs/screenshots/r85-queue-gossip.png`（该帧显示 `2 待投 · 5 已投 · 0 失败`，并有一条 `URL error` 的失败订阅，正好是失败路径的真实留痕）。

## 4 本轮遗留

1. **扇出没有上限**：被大量订阅的节点撤链会同时向所有订阅者入队，队列会从"解耦"退化为"雪崩缓冲"。需要批量合并 + 每边并发上限。
2. **断边不自愈**：传播期断开的边不会补投，仍靠 `since_seq` 增量拉。
3. **payload 未压缩**：带的是完整信封（含 JWK），比只带摘要贵。
4. **恰好一次未保证**：进程被杀后 `pending` 行会保留并在重启后继续投，但没有去重核对——对通知语义够用，对"必须送达"不够。
5. 论文仍缺 E3/E5 全量；异地跨城 RTT 未测。

## 5 下一轮建议（按价值排序）

1. **异地双机**：把 B 部到云主机 `106.52.75.58`，测真实跨城 RTT，并把 `node_trust` 接进节点发现——这是 E6 唯一还没量化的那一维。
2. **扇出限速 + 批量合并**：把 N 条单发并成批量推送，每边并发上限 2，附压测对比（1/10/50 订阅者下的撤链响应与到达时延）。
3. **断边自愈**：把增量拉升级为定期对账（每 5 min 对一次 `ledger_seq`），并给出"对账 vs gossip"的成本对照。
4. **3D 侧请求门**：做出"按目标拉描述"的请求路径，几何门才能真正成为请求门，而不是只做标签更新裁剪。
5. 换检索专用编码器（本机无网，需先在可联网环境准备好模型再拷入）。

## 6 命令

```powershell
# 迁移 + 守卫
& ".venv\Scripts\python.exe" -c "from app.db import apply_migrations; apply_migrations(verbose=True)"
$env:COGNITION_WEB="0"; & ".venv\Scripts\python.exe" -m pytest -p no:cacheprovider -q tests\test_r85_gossip.py tests\test_r84_push.py

# 三进程实测（需先起 A:8010，脚本自起 B:8011 / C:8012 并在结束时清理）
& ".venv\Scripts\python.exe" scripts\r85_gossip.py
```
