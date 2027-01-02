# 实现状态（STATUS_REPORT）

生成时间：2026-12-19（v6 更新：值班表 + 升级自动派单、站内通知 90 天保留期清理；SMTP/短信列为预留不计入）

> **注意（R246，2027-01-02）**：工单 / SLA / 值班表已整体删除（用户口径「工单没意义」），本文涉及
> `tickets*`、`oncall*`、`ticket_sla_sweep` 的段落只描述当时状态，不再对应现役代码。

## 结论

仓库已按手册建好并跑通：51 个迁移全部应用（`applied=51 skipped=0 failed=0`）、
`/api/health` 返回 `ok:true` 且 `schema_versions=51`、`pytest -q` **77 passed**、
`scripts/acceptance_matrix.py` **22/22 PASS**、`scripts/run_all_checks.ps1` **ALL PASS**、
工作台壳层可打开并展示 KPI / AI 搜索 / 授权 / 合规 / 任务。

实测证据（2026-12-19，本机 Windows，Python 3.12.10）：

| 项 | 结果 |
|---|---|
| 迁移 | 51 个全部应用 / 二次运行 skipped=51 / failed=0（幂等重跑） |
| 迁移编号 | 51 个连续（001–051），`check_migrations.py` 无缺号（exit 0） |
| 表结构 | 89 张表，`schema_check.py` 缺失 0（exit 0） |
| doctor | `[OK] python version: 3.12.10`、`applied=51 pending=0`，无 `[FAIL]` |
| 健康检查 | `{"ok":true,"files":1,"chunks":1,"schema_versions":51}` |
| 测试 | 77 passed（23 → 34 → 44 → 60 → 69 → 73 → 值班表与保留期后 77） |
| 验收矩阵 | 22/22 PASS（首轮 6 项 → 本轮 22 项） |
| 路由 | OpenAPI 115 条 HTTP 路径 + 1 条 WebSocket（`/ws/world/{world_id}`）+ `/metrics` 200 |
| 后台任务 | `/api/tasks/registered` → count=8 running=8（新增 `ticket_sla_sweep`，首延迟 30s） |
| 服务商通道 | `/api/providers/status` → 9 个通道全 mock 且 `ready:true` |
| 支付链路 | 下单 → alipay mock 回调 `success` → 订单 `paid` → 许可 1 条 → 快照 1 条 → 开票 `INV…` |
| 前端 | app.html 截图（1440×900）见 `docs/screenshots/app-home.png`；状态页 v4 含「实时通道」「二次验证」「工单 SLA」三卡，见 `docs/screenshots/status-v4.png` |

## 阶段 B 切片 3–5 验收（本轮）

| 切片 | 验收项 | 结果 |
|---|---|---|
| 切片 3 | 后台任务注册表 `/api/tasks/registered` | **7/7 running**（settlement_reconcile / redflush_retry / retention_purge / compute_dispute_auto / outbox_dispatch / anchor_retry / wal_checkpoint） |
| 切片 3 | `/api/tasks/status` 计数 | outbox_pending / settlement_submitted / redflush_pending / retention_due 均为 0，字段可用 |
| 切片 4 | 2FA 全流程 | enroll → verify 启用 → 无 totp 登录 401 `invalid_totp` → 带 totp 200 → disable 需正确码 |
| 切片 4 | 找回密码吊销会话 | reset-request → reset-confirm → 旧 token 401、旧密码 401、新密码 200、token 一次性 |
| 切片 5 | `/metrics` | 200 |
| 切片 5 | `/api/ask` 标识 | 返回 `ai_generated:true` + `ai_label`，中文提问 200 |
| 切片 5 | `login.html` 等页面 | `/login.html` `/status.html` `/reset.html` `/admin.html` `/invoices.html` `/inbox.html` 均 200（新增裸路径路由） |
| 切片 5 | 前端截图 | `docs/screenshots/status-v2.png`（7 任务 + 9 通道）、`login.png`、`app-home-v2.png` |

本轮同时修掉一个演示级 bug（手册 Errata 8）：中文查询会让 FTS5 抛
`fts5: syntax error near ""`，`/api/search` 与 `/api/ask` 直接 500；已改为
`build_match_query()` 逐词加引号，文件名索引用前缀匹配。

## 本轮增量（对应《架构师确认》第五节"立即可做"）
| # | 事项 | 落点 | 结果 |
|---|---|---|---|
| 1 | 勘误独立成文 | `docs/HANDBOOK_ERRATA.md`（Errata 1–7） | 已完成，未改手册正文 |
| 2 | 服务商状态接口 | `app/providers/status_api.py` + `app/providers_status_api.py` | `GET /api/providers/status` 200，9 通道 |
| 3 | doctor 版本检查 | `scripts/doctor.py` | <3.11 `[FAIL]`+exit1、≥3.13 `[WARN]`、3.12 → `[OK]` |
| 4 | 测试 ↔ 22 项缺口清单 | `docs/ACCEPTANCE_COVERAGE.md` | 34 用例逐一映射，缺 16 项已全部补齐 |
| 5 | 后台任务注册确认 | `app/tasks_api.py::/api/tasks/registered` | count=4 running=4 |
| 附 | README Python 版本约束 | `README.md`「## Python 版本」 | 三段式：本地 3.12 / CI 3.11 / 生产 3.11 禁 3.13 |
| 附 | 向量优先级下调 | `docs/REMAINING_v2.md` | 向量 P1 → P2，写明 MVP 基线 FTS5+jieba、LanceDB > Qdrant、空表期 `matched_by=fts` |

## 验收矩阵 6 → 22（阶段 A 已完成）

新增 16 项按架构师给的优先级落地：认证权限（14/15/16）→ 商业化（9/10/11）→ 支付细节（3/4/5/6）→ 其余。

- 认证权限：5 次失败锁 423、Bearer 越权 403、审批链
- 商业化：退款撤销+红冲、退款幂等、分账提交+对账、未登记数据集 403、登记流程成功
- 支付细节：支付宝裸 base64 公钥、回调时间窗、微信平台证书验签 + APIV3 解密、电子签 CA 回调
- 其余：门禁拦截/放行、隐私加密脱敏留存、LWW、AI 标识、证据包防篡改

配套新增能力：`app/rbac.py::require_dep`、`app/finance_api.py`（`/api/finance/refund`、`/api/finance/settle`，按 `docs/PERMISSIONS.md` 权限点真拦截）、
门禁补齐 realname/rule/payment blocker、证据包 verify 改为真校验（文件存在 + sha256 + manifest 可读）。

## 已实现

- 知识库：导入、解析（PDF/DOCX/图片 OCR/文本）、分块、FTS5 检索、文件名检索、带引用问答（Ollama 可选）
- 交易：订单、支付宝/微信回调（验签、金额/商户/时间窗校验、幂等）、许可签发、发票开具与红冲
- 合规：合规快照（哈希 + Ed25519）、证据包（zip + manifest hash + 防篡改校验）、锚定、电子签、隐私加密与留存清理、交易门禁
- 治理：账号会话、失败锁定、密码重置、TOTP、RBAC 权限点（HTTP 真拦截）、高风险审批、工单、举报
- 数据资产：数据集登记、重要数据评估、跨境管控、算力市场（调度/执行/计费/争议）
- 世界：world 与 session、串流会话计费、WebSocket 中继、WebRTC 能力探测
- 多端：LWW 同步、CRDT OR-Set、节点注册、备份（含加密）
- 前端：单页工作台 + 登录/重置/后台/发票/收集箱/状态页 + PWA + Three.js 引擎骨架（ECS/动画/LOD/网络/物理）

## 手册未给出代码、按接口补齐的模块

`auth_middleware.py`、`twofa.py`、`minor.py`、`cross_border.py`、`assessment.py`、`registration.py`、
`anchor.py`、`sync_lww.py`、`crdt_sync.py`、`compute_scheduler.py`、`compute_executor.py`、
`compute_disputes.py`、`compute_api.py`、`stream_api.py`、`stream_webrtc.py`、`esign_api.py`、
`snapshot_api.py`、`invoices_api.py`、`finance_api.py`、`providers/*_real.py`（6 个），以及 `web/` 其余页面、
`deploy/`、`docs/`、`scripts/`、`tests/` 中的补全项。这些模块按现有 schema 与错误码约定实现，
真实服务商通道均以"未配置即降级 mock + 明确 reason"的方式处理。

## 落地时对手册的必要修正

详见 `docs/HANDBOOK_ERRATA.md`（Errata 1–7，含"手册写法 / 问题 / 修正 / 验证"四段）。
要点：

1. `025-028_reserved.sql` 单文件被 `^(\d+)_.*\.sql$` 漏读 → 拆 4 个文件
2. 退款链路缺 `orders.refunded_at` 等 3 列 → 031 追加
3. `from providers import …` → `from app.providers import …`
4. router 自动装载只认 `*_api` → 4 个装载壳
5. `sqlite3.Row` 无 `.get()` → 先 `dict(row)`
6. mock 通道强验签致本地回调必败 → mock 跳过验签，金额/商户/时间窗/幂等保留
7. `wechat.py` 用 `serialization.load_pem_x509_certificate`（不存在）→ `x509.load_pem_x509_certificate`

本轮另外修正两处手册未覆盖的自身缺陷：`registration_id` 未绑 `dataset_id` 会撞 UNIQUE；
门禁与证据包 verify 原先校验过弱（已补 realname/rule/payment 与 sha256 真校验）。

## 已知限制

- 向量检索未接入（`embeddings` 表空），检索为纯 FTS5；按架构师口径降为 P2，MVP 基线 = FTS5 + jieba
- 真实支付/签章/开票/公证通道未配置，走 mock（状态可查 `GET /api/providers/status`）
- WebRTC 未装 `aiortc` 时降级为 WebSocket 中继
- Python 环境为 3.12（本地可，CI 固定 3.11，生产统一 3.11 禁 3.13；`doctor.py` 已拦）
- 实名门禁以 `sha256(orders.buyer)` 作为主体键做 `id_hash` 绑定（MVP 约定，接真实实名厂商后改为实名流水号绑定）

## 阶段 B 切片 6 与切片 4 尾巴（v3 本轮）

| 项 | 验收口径 | 结果 |
|---|---|---|
| 算力 dispatch → report | `POST /api/compute/jobs/{id}/dispatch` → `GET …/report` | 真机：tasks=1 / succeeded=1 / units=1 / amount=0.25 CNY；重复派发幂等不重复计费 |
| 算力 payload 修复 | `compute_tasks.payload_json` 为合法 JSON | `json.loads(...)["job_type"]=="generic"`（Errata 9） |
| 无 provider | `capability` 无人接单 | `ok:false, reason:no_provider_available`，报告 tasks=0，不 500 |
| WS 双客户端 | `/ws/world/{id}` 两个连接互见 | join clients=1/2/2；`from` 为自增 client_id；非 JSON 文本容错转发 |
| WS 鉴权 | 错 token / 错 world 的 session / 已关闭 session | 4401 / 4403 / 4403 |
| 房间清空 | 双方断开后 `GET /api/ws/rooms` | `{"rooms":[]}` |
| 2FA 备份码 | 签发 8 枚 → 登录可用一次 → 二次必拒 | 401 `invalid_backup_code`；容错（小写/无连字符）仍拒重复消费 |
| 备份码轮换 | 重新签发 | 未用旧码全部失效，新码可用 |
| 关闭 2FA | disable | 该用户备份码清空为 0，残留 backup_code 不成为后门 |
| step-up 改密 | 开 2FA 用户改密 | 无码 401 `step_up_required`、错码 403、对码 200 且全部会话吊销 |
| step-up 退款 | 开 2FA 的 admin 调 `/api/finance/refund` | 无码 401；带码后业务码正常（404 而非 500，Errata 10） |
| 汇总 | `run_all_checks.ps1` | pytest 60 passed / 矩阵 22/22 / ALL PASS |

## P1 工单 SLA 计时与超时升级（v4 本轮）

口径：时间一律存 **UTC 朴素时间**（与库里 `datetime('now')` 同源，展示层不做本地换算，避免跨时区二次偏移）。

策略表（`app/tickets_sla.py::POLICY`，单位小时：响应 / 解决）：

| 优先级 | 首次响应窗口 | 解决窗口 | 超时升级 |
|---|---|---|---|
| urgent | 1 | 4 | 响应超时 → L1 值班；解决超时 → L2 主管；再超一个解决窗口 → L3 管理者代表 |
| high | 4 | 12 | 同上 |
| normal | 8 | 48 | 同上 |
| low | 24 | 72 | 同上 |

| 验收项 | 口径 | 结果 |
|---|---|---|
| 迁移 | `049_ticket_sla.sql` | tickets 增 8 列（`sla_hours / resolution_hours / sla_due_at / resolution_due_at / first_response_at / escalate_level / escalated_at / breach_at`）+ `ticket_events` + 两索引；`applied=['049']`，表 87 |
| 建单落策略 | `POST /api/admin/tickets` | 回显 `sla_hours`、`resolution_hours`、`sla_due_at`、`resolution_due_at`，并写 `sla_set` 事件 |
| 首响计时 | `POST /{id}/reply` 非内部回复 | `first_response_at` 落库、`mark_first_response` 记事件、响应线停表、返回 `first_response:true`；内部备注不算首响 |
| 内部备注 | `internal:true` 回复 | 不推进首响（有用例守护，防止客服"自说自话"刷 SLO） |
| 临近提醒 | `WARN_RATIO=0.25`（剩余不足 25%） | 写 `due_soon:{target}` 事件，同一目标只发一次 |
| 超时升级 | 响应线 / 解决线 | 响应超时 → L1；解决超时 → L2；再超一窗 → L3；每次升级写 `escalated` 事件（from/to/reason） |
| 已关闭不升级 | `status in (closed, resolved)` | 扫单跳过，不改级别 |
| 汇总 | `GET /api/admin/tickets/sla/summary` | 未关闭数 / 已超时 / 临近超时 / 已升级 / 按优先级 / 最近到期剩余秒 |
| 手工补扫 | `POST /api/admin/tickets/sla/sweep` | 需 `admin:ops`；返回 `scanned / due_soon / breached / escalated / operator` |
| 后台任务 | `ticket_sla_sweep` | 注册表 8 项全 running，`/api/tasks/registered` count=8 |
| 用例 | `tests/test_ticket_sla.py` | 9 passed；全量 69 passed |
| 状态页 | 「工单 SLA」卡 | 真机 `status-v7.png`（已超时 1 / 已升级 1 / 通知 3 未读 3 / 当前值班 L1 #3）；清理后基线 `status-v8.png` |
| 汇总 | `run_all_checks.ps1` | 迁移 51 / 表 89 / 77 passed / 矩阵 22/22 / ALL PASS |

演示数据（真实库，可清理）：ticket #1「【演示】企业客户催开票（已超时）」urgent 3h 前创建 → breach + L1；
ticket #2「【演示】数据集授权疑问（临近超时）」urgent 0.85h → due_soon；ticket #3「【演示】素材下载失败（已关闭）」normal 已关闭。
清理：删 `tickets` / `ticket_replies` / `ticket_events` 中 subject 含「【演示】」的行。

## 站内通知（v5 本轮，SLA 闭环）

工单 SLA 的升级不再只落事件：新增 `notifications` 表与 `app/notify.py`，扫单时给 **ops 值班人**
（拥有 admin 角色的用户；无 admin 时退化为 1 号用户，避免漏报）各发一条站内信，`dedupe_key` +
`(user_id, dedupe_key)` 唯一索引保证重复扫单不重复发信。

| 通知类型 `kind` | 触发 | 去重键 |
|---|---|---|
| `ticket.sla_warning` | 剩余 ≤ 25% 窗口 | `ticket:{id}:due_soon:{respond\|resolve}` |
| `ticket.sla_breach` | 计时线超时 | `ticket:{id}:breach:{respond\|resolve}` |
| `ticket.sla_escalated` | 升级到 L1/L2/L3 | `ticket:{id}:escalate:{level}` |

| 验收项 | 口径 | 结果 |
|---|---|---|
| 迁移 | `050_notifications.sql` | `notifications` 表 + 唯一去重索引 + 用户/业务域索引；表 88 |
| 发信 | `sweep_once()` | 真机：urgent 超时单 → `ticket.sla_breach` + `ticket.sla_escalated`；urgent 临近单 → `ticket.sla_warning` |
| 去重 | 连扫两次 | 通知条数不变（3 → 3） |
| 读信 | `GET /api/notifications` · `/count` · `POST /{id}/read` · `/read_all` | 未读 3 → 读 1 条 2 → read_all 0；重复读返回 `changed:false` |
| 隔离 | 两个值班人 | 各得一份，A 已读不影响 B 的未读数 |
| 状态页 | 「站内通知」行 | `docs/screenshots/status-v5.png` 显示 `3 条 · 未读 3 条` |
| 数据清理 | 演示/验证工单与账号 | 按指示清空：`tickets / ticket_events / ticket_replies / notifications` 归零，`demo_ops_23d31f` 与 `veri_ops` 已删；清理后基线 `status-v6.png` |
| 用例 | `tests/test_notify.py` | 4 passed；全量 73 passed |

## 值班表与自动派单 + 通知保留期（v6 本轮）

**值班表**：`051_oncall.sql` 建 `oncall_roster(level, user_id, start_at, end_at, note)`，班次是 UTC 半开区间，
同级别命中多条取 `start_at` 最新（临时顶班可覆盖原班次）。升级时 `_escalate()` 调 `oncall.assignee_for()`：
命中当班人就自动写 `tickets.assignee_id`、记 `assigned` 事件（`oncall L1 → user N`），并单独给该人发
`ticket.assigned` 站内信；没命中就只升级不派单（工单留在队列里等人工 assign）。

**通知保留期**：`retention.purge_notifications(days=90)` 删除 90 天前的站内信，已编入 `retention_purge_task`
每小时的循环（与隐私数据清理同频）。

| 验收项 | 口径 | 结果 |
|---|---|---|
| 迁移 | `051_oncall.sql` | `oncall_roster` + `(level, start_at, end_at)` 索引；表 89 |
| 自动派单 | urgent 超时 → L1 | 真机：`escalated[0].assignee_id=3`，工单 `assignee_id=3`，events `… escalated → assigned` |
| 派单通知 | 命中当班人 | 该人收到 `ticket.assigned`「你接手了工单 #6（L1 值班）」；连扫两次不重复 |
| 未命中班次 | 班次已过期 | 只升级不派单，`assignee_id` 保持 NULL；`snapshot()['1']=None` |
| 值班接口 | `GET /api/admin/oncall`、`POST`（`admin:ops`）、`DELETE`、`GET /api/oncall/current` | 建/查/删通；`level=9` → 422；非 admin 建 → 403；重复删 → 404 |
| 状态页 | 「当前值班」行 | `status-v7.png` 显示 `L1 #3 / L2 — / L3 —`，徽标 `oncall` |
| 保留期 | `purge_notifications()` | 120 天前的通知被删、当天保留；`retention_purge_task` 每小时跑一次 |
| 用例 | `tests/test_oncall.py` | 4 passed；全量 77 passed |
| 预留不计入 | SMTP / 短信 | 按指示本轮不动；`REMAINING_v2.md` 标注"站内通知已通，邮件/短信仍需凭据" |
