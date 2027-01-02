# HANDOFF 手册勘误 v1.1 → v1.2

日期：2026-12-19　修正人：豆包（开发执行）　确认人：架构师

本文件为独立勘误，不修改手册正文，便于追溯。仓库实际采用的写法即为"修正"列。

> **注意（R246，2027-01-02）**：工单 / SLA / 值班表已整体删除，本文中 Errata 13–16 关于
> `app/tickets_sla.py`、`oncall_roster`、`ticket_sla_sweep` 的口径仅作历史记录。

---

## Errata 1：025-028 单文件被迁移器正则漏读

- **手册**：`app/migrations/025-028_reserved.sql`（一个文件承载 4 个编号）
- **问题**：`app/db.py` 的 `_list_migration_files()` 用 `^(\d+)_.*\.sql$` 匹配文件名，
  `025-028_reserved.sql` 在 `025` 后面是 `-` 不是 `_`，整条被丢弃 → 只有 44 个版本，永远到不了 47
- **修正**：拆成 4 个文件

```
app/migrations/025_reserved.sql
app/migrations/026_reserved.sql
app/migrations/027_reserved.sql
app/migrations/028_reserved.sql
```

- **验证**：`scripts/check_migrations.py` → `迁移文件 47 个，最大编号 47`，exit 0

---

## Errata 2：退款链路缺列

- **手册**：031 只给 `invoices` 加了红冲字段
- **缺**：`orders.refunded_at`、`effect_licenses.revoked_at`、`dataset_licenses.revoked_at`
- **症状**：`app/refund.py` 抛 `sqlite3.OperationalError: no such column: refunded_at` / `revoked_at`
- **修正**：`031_refund_redflush.sql` 追加

```sql
ALTER TABLE orders ADD COLUMN refunded_at TEXT;
ALTER TABLE effect_licenses ADD COLUMN revoked_at TEXT;
ALTER TABLE dataset_licenses ADD COLUMN revoked_at TEXT;
```

- **验证**：`tests/test_refund_redflush.py` 通过（许可撤销 + 红冲 + 二次退款幂等）

---

## Errata 3：`from providers import ...` 路径错

- **手册**：代码放 `app/providers/`，`app/payments.py` 却写 `from providers import alipay`
- **问题**：顶层不存在 `providers` 包，import 失败 → 支付路由整块装载失败（回调 404）
- **修正**：改为 `from app.providers import alipay as alipay_p` / `wechat as wechat_p`

---

## Errata 4：router 自动装载只认 `*_api` 后缀

- **手册**：`_autoload_routers()` 只扫 `name.endswith("_api")`
- **漏装**：`payments.py`、`relay.py`、`stream_webrtc.py`、`metrics.py`（有 `router` 但不叫 `*_api`）
- **症状**：`POST /api/payments/callback/alipay` 404、`/metrics` 404、`/api/relay/*` 404
- **两条修法**：
  - A) 文件改名 `payments_api.py` 等（会偏离手册目录树）
  - B) 装载逻辑改为"模块有 `router` 属性就 include"，不依赖命名
- **仓库现状**：保留手册目录树 + 4 个装载壳（`app/payments_api.py`、`relay_api.py`、`stream_webrtc_api.py`、`metrics_api.py`），
  即"命名不绑定、装载壳兜底"，后续可平滑切到方案 B
- **验证**：`openapi.json` 96 条路径，`/metrics` 200

---

## Errata 5：`sqlite3.Row` 不支持 `.get()`

- **手册**：7.4 `licenses.py`、7.5 `snapshots.py` 用 `ds.get("registration_status")`、`payment.get("provider_trade_no")`
- **问题**：`sqlite3.Row` 没有 `.get()`，抛 `AttributeError`
- **修正**：先 `dict(row)` 再 `.get(...)`（保留"列可能不存在"的容错语义），或直接 `row["col"]`
- **验证**：`tests/test_registration.py`、`tests/test_compliance_chain.py` 通过

---

## Errata 6：mock 通道下强验签

- **手册**：支付回调无条件验签（缺 `sign` 即 400），未区分真实 / mock 通道
- **问题**：`ALIPAY_PROVIDER=mock` 时本地联调的回调永远 `fail`，主链路无法验证；
  微信 mock 还会直接 `missing_headers` 抛错
- **修正**：
  - `ALIPAY_PROVIDER != mock` 才验签 + 商户校验 + 时间窗校验；mock 下跳过，但**金额校验与幂等仍保留**
  - `WECHAT_PROVIDER == mock` 走明文 JSON（`resource_plain`），真实通道仍验签 + AES-GCM 解密
- **安全性说明**：mock 分支由 `*_PROVIDER` 环境变量控制，生产 `.env.prod` 必须显式设为 `real`；
  `/api/providers/status` 可随时核对当前通道
- **验证**：`tests/test_payment_callback.py`（含幂等、金额不符拒绝）

---

## Errata 7：`serialization.load_pem_x509_certificate` 不存在

- **手册**：`app/providers/wechat.py` 的 `verify_signature()` 写
  `serialization.load_pem_x509_certificate(...)`
- **问题**：该方法在 `cryptography.x509` 下，`primitives.serialization` 里没有
  → 真实通道回调必抛 `AttributeError`，被包成 `signature_invalid:...` 一律 400
- **症状**：mock 通道测不出来（mock 走明文 JSON 分支），切到 real 才暴露
- **修正**：

```python
from cryptography import x509
cert = x509.load_pem_x509_certificate(platform_cert_pem.encode("utf-8"))
```

- **验证**：`tests/test_payment_crypto.py::test_wechat_cert_callback_success`
  （自签平台证书 + APIv3 AES-GCM 加密体 → 200 `{"code":"SUCCESS"}` → 订单 paid）

---

## Errata 8：`search_fts` 直接用分词结果做 MATCH，中文查询必炸

- **手册**：`app/indexer.py::search_fts()` 写 `tokens = tokenize_zh(query)` 后
  `WHERE chunks_fts MATCH ?`，参数就是 `"工作台 是 什么"` 这种空格串
- **问题**：FTS5 把裸符号与空串当语法解析，中文/标点查询抛
  `sqlite3.OperationalError: fts5: syntax error near ""` → `/api/ask`、`/api/search` 直接 500
- **症状**：英文单词查询（`test`）能过，一换成中文就 500，最容易在演示时踩
- **修正**：

```python
def build_match_query(text, prefix=False):
    parts = []
    for tok in tokenize_zh(text).split():
        tok = tok.strip()
        if not tok or tok.upper() in {"AND", "OR", "NOT", "NEAR"}:   # FTS 关键字
            continue
        if not any(ch.isalnum() for ch in tok):                      # 纯标点
            continue
        quoted = '"' + tok.replace('"', '""') + '"'
        parts.append(quoted + "*" if prefix else quoted)
    return " OR ".join(parts)
```

  `search_fts` 用默认（整词），`search_filename` 用 `prefix=True`
  —— 因为 `files_fts` 是 unicode61 分词，中文整段是一个 token，
  必须 `"工作台"*` 才能命中"工作台说明.md"。

- **验证**：`tests/test_search_query.py`（中文整句、纯标点、FTS 关键字、文件名前缀）
  + 实机 `POST /api/ask {"q":"工作台是什么"}` → 200 且带 `ai_generated:true`

---

## 附：本次执行另外发现、未列入 7 条的两处



1. `tasks_boot.TASKS` 中 `compute_dispute_auto` 指向同步函数 `auto_resolve_stale`
   （另有异步版 `auto_resolve_task`），`_wrap` 已兼容两者，无需改动，但命名建议统一。
2. 手册 Part 4.3「占位重定向页（7 个）」只列了 6 个文件名（dashboard / licensing / compliance /
   universe / world_runner / rules），第 7 个实际是 `index.html` 单独给出；仓库按 6 + 1 落地。

---

## Errata 9-11（切片 6 / 切片 4 尾巴，2026-12-19）

### Errata 9 · `compute_tasks.payload_json` 存的是裸字符串，派发即失败

- **症状**：`POST /api/compute/jobs/{id}/schedule` 成功、任务 `queued`，
  但 `run` 之后一律 `failed`，`last_error` 为 `Expecting value: line 1 column 1 (char 0)`；
  报告里 `totals.succeeded` 永远 0，而"单测 44 全绿"——因为算力链此前没有用例。
- **根因**：`compute_scheduler.schedule_job()` 把 `job["job_type"]`（如 `generic`）原样写进
  `payload_json`；`compute_executor.run_task()` 直接 `json.loads(task["payload_json"])`，必抛。
  mock 分支同样走 `json.loads`，所以"本地 mock"也救不了。
- **修复**：调度侧写 `json.dumps({"job_type":…, "dataset_id":…})`；
  执行侧对历史脏数据回落 `{"raw": payload}`，不再把老任务判死。
- **验证**：`tests/test_compute_chain.py::test_payload_is_json_not_bare_string` +
  `test_dispatch_runs_and_reports`（真机 `scripts/smoke_slice6.py` 打运行中服务，amount=0.25/units=1）。

### Errata 10 · 财务接口把业务异常抛成 500

- **症状**：`POST /api/finance/refund {"payment_id": 999999}` → 500 + 堆栈，
  而不是 404；接 step-up 后同样把 `ValueError` 直接冒到客户端。
- **根因**：`refund_payment()` / `submit_split_for_order()` 用 `ValueError("payment_not_found")`
  表达业务失败，`finance_api.py` 未做映射。
- **修复**：`finance_api` 统一 `except ValueError` → `404`（含 `not_found`）/ `409`（其余），
  错误体保留原始码，前端可判。
- **验证**：`tests/test_stepup.py::test_finance_refund_requires_step_up`（无 2FA → 404、
  有 2FA 无码 → 401 `step_up_required`、带码 → 404 而非 500）。

### Errata 11 · WorldHub 有实现但没有路由；`from` 字段是内存地址

- **症状**：`app/ws_world.py` 的 `WorldHub` 齐全，但全仓没有任何 `@router.websocket`，
  前端 `universe.html` 连不上，`/api/ws/rooms` 也不存在——"双浏览器互见"无法验证。
- **根因**：切片 2 只落了 hub，路由留到切片 6，`relay()` 里用 `id(sender)` 当发送方标识。
- **修复**：新增 `app/ws_api.py` 挂 `/ws/world/{world_id}`（token / session 校验、join/leave/state）；
  hub 改为自增 `client_id`，不再泄漏内存地址；新增 `GET /api/ws/rooms` 供状态页与联调。
- **验证**：`tests/test_ws_world.py`（双客户端互见、非 JSON 容错、错 token 4401、
  错 world 的 session 4403、已关闭 session 4403）+ 真机 `scripts/smoke_slice6.py`。

### Errata 12 · 手册未定义 SLA 的存储时区与升级层级

- **症状**：手册 P1 只写"工单 SLA 计时与超时升级"，没给窗口数值、时间口径和升级层级；
  若按本地时间写 `sla_due_at`，与库里 `datetime('now')`（UTC）比较会整体偏 8 小时，
  表现是"刚建的 urgent 工单立刻显示已超时"或"永远不超时"。
- **修复**：统一 **UTC 朴素时间**口径（`app/tickets_sla.py` 顶部注释），`created_at` 原样参与计算，
  展示层如需本地时间自行换算；策略表固定 urgent 1h/4h、high 4h/12h、normal 8h/48h、low 24h/72h；
  升级固定三级 L1 值班 / L2 主管 / L3 管理者代表，未接入人员目录时只落 `escalate_level` 与 `ticket_events`。
- **权限**：`sla/sweep` 是写操作，加 `require_dep("admin:ops")` 并回显 `operator`；
  `sla/summary` 只读，依赖中间件（`WORKBENCH_API_TOKEN` / 局域网）保护，生产必须配 token。
- **验证**：`tests/test_ticket_sla.py` 9 passed；真机 `status-v4.png`（已超时 1 / 临近 1 / 已升级 1）。

### Errata 13 · 后台任务数量口径（手册 4 项 vs 现状 8 项）

- **背景**：手册 `TASKS` 只列 4 项（settlement_reconcile / redflush_retry / retention_purge / checked 类），
  实际实现为 8 项，多出的 4 项是补缺口：`compute_dispute_auto`（算力争议自动裁决）、
  `outbox_dispatch`（发件箱重投）、`anchor_retry`（锚定重试）、`wal_checkpoint`（WAL 检查点）、
  外加本轮 `ticket_sla_sweep`。
- **决定（产品方口径：自己判断）**：保留 8 项，理由——这 5 项都是"不跑就漏账/漏信/漏升级"的补偿任务，
  删掉会留下静默失败；状态页与 `/api/tasks/registered` 直接暴露 8 项，便于运维核对。
- **约束**：新增后台任务必须在 `tasks_boot.TASKS` 注册（含首延迟），并补一条 `test_tasks_registry.py` 断言，
  否则 `run_all_checks.ps1` 的注册表检查会失衡。

### Errata 14 · 通知对象为空时的兜底

- **症状**：全新库里没有任何 admin 用户，SLA 升级通知会静默丢弃——线上表现为"升级了但没人收到"。
- **修复**：`notify.ops_user_ids()` 在 admin 集合为空时退化为 1 号用户（`SELECT id FROM users ORDER BY id LIMIT 1`），
  并在 `tests/test_notify.py` 用显式 admin 用户覆盖正常路径；生产必须至少保留一个 admin 账号。

### Errata 15 · 值班表与自动派单的边界（手册未定义）

- **手册缺口**：只要求"SLA 超时升级"，没说升给谁、怎么落地到人。
- **本仓口径**：`oncall_roster` 存三级班次（UTC 半开区间 `[start_at, end_at)`），升级命中同级别"此刻在班"
  的班次就自动 `assignee_id` + 记 `assigned` 事件 + 单独发 `ticket.assigned`；未命中只升级不派单。
  同级别多条命中取 `start_at` 最新，便于临时顶班覆盖原班次。
- **不改状态机**：自动派单只改处理人，工单状态仍由 `escalate_level` 与 `status` 决定；人工 assign 仍然可用，
  下次升级命中新班次会覆盖（升级即换人接手，这是期望行为）。
- **验证**：`tests/test_oncall.py` 4 passed（命中/未命中/接口/保留期）+ 真机 `status-v7.png`。

### Errata 16 · 站内通知会癌积，必须有保留期

- **症状**：`ticket_sla_sweep` 每 30s 跑一次，长期运行后 `notifications` 会持续增长，且已读旧信无人清理。
- **修复**：`retention.purge_notifications(days=90)`，`retention_purge_task` 每小时调用；保留期常量
  `NOTIFY_RETENTION_DAYS=90` 可调。隐私域（`personal_data_retention`）与通知域分开统计，互不影响返回值。
- **验证**：`tests/test_oncall.py::test_notification_retention_purge`（120 天前删、当天留）。
