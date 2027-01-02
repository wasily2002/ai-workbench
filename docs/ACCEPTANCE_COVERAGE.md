# 验收覆盖清单（22 项口径 ↔ 60 个用例）

日期：2026-12-19　执行：豆包（开发执行）
实测：`pytest -q` → **60 passed**；`python scripts\acceptance_matrix.py` → **22/22 PASS**

## 一、22 项验收 → 用例映射

| # | 验收项 | 对应用例 | 结果 |
|---|---|---|---|
| 1 | health ok | HTTP `/api/health`（另 `test_e2e.py::test_health`） | PASS |
| 2 | migrations=48 | HTTP `schema_versions==48`（期望值取 `app/migrations` 实际文件数，不再写死） | PASS |
| 3 | 支付宝裸 base64 公钥兼容 | `test_payment_crypto.py::test_alipay_bare_base64_key` | PASS |
| 4 | 回调时间窗超时被拒 | `test_payment_crypto.py::test_alipay_time_skew_rejected` | PASS |
| 5 | 微信证书回调 success | `test_payment_crypto.py::test_wechat_cert_callback_success` | PASS |
| 6 | 电子签 CA 回调更新 sign_status | `test_esign_gate.py::test_esign_callback_updates_sign_status` | PASS |
| 7 | 门禁拦截未签/未实名/未确认/未支付 | `test_esign_gate.py::test_gate_blocks_unsigned_unverified_unconfirmed` | PASS |
| 8 | 门禁条件齐备后放行 | `test_esign_gate.py::test_gate_passes_when_all_conditions_met` | PASS |
| 9 | 退款撤销许可 + 发票红冲 | `test_refund_redflush.py::test_refund_revokes_license_and_red_flushes_invoice` | PASS |
| 10 | 退款幂等 | `test_refund_idempotent.py::test_refund_idempotent` | PASS |
| 11 | 分账提交 + 对账 | `test_settlement.py::test_split_submit_and_reconcile` | PASS |
| 12 | 未登记数据集许可被拒 | `test_registration.py::test_dataset_requires_registration` | PASS |
| 13 | 登记流程成功 | `test_registration.py::test_registration_flow` | PASS |
| 14 | 5 次错误登录锁定 423 | `test_auth.py::test_lockout_after_failed_attempts` | PASS |
| 15 | Bearer token 越权 403 | `test_rbac_bearer.py::test_rbac_with_bearer` | PASS |
| 16 | 高风险操作审批链 | `test_rbac_approval.py::test_approval_flow` | PASS |
| 17 | 隐私字段加密/脱敏/留存 | `test_privacy.py::test_encrypt_roundtrip_and_masks` | PASS |
| 18 | LWW 后写胜出 | `test_sync_lww.py::test_remote_wins_with_higher_clock` | PASS |
| 19 | AI 回答带标识 | `test_ai_label.py::test_answer_carries_ai_label` | PASS |
| 20 | 文件列表可用 | HTTP `/api/files/list`（另 `test_e2e.py::test_import_search`） | PASS |
| 21 | 下单出 OTN 单号 | HTTP `POST /api/commerce/orders`（另 `test_e2e.py::test_create_order`） | PASS |
| 22 | 证据包 verify valid | `test_evidence_pack_verify.py::test_evidence_pack_verify` | PASS |

## 二、34 个用例里"不在 22 项内"的补充用例（12 个）

这些是矩阵口径之外的加固，覆盖 22 项之外的边界与回归：

| 用例 | 覆盖点 |
|---|---|
| `test_auth.py::test_register_login_me` | 注册 → 登录 → me（切片 4 主链路） |
| `test_compliance_chain.py::test_snapshot_chain_and_verify` | 快照链哈希一致性 + 生成幂等 |
| `test_e2e.py::test_rule_lifecycle` | 规则 draft → published → effective |
| `test_eval_gate.py::test_eval_thresholds` | 评估阈值门禁（eval/thresholds.json） |
| `test_payment_callback.py::test_alipay_mock_callback_is_idempotent` | 回调重复投递幂等 |
| `test_payment_callback.py::test_amount_mismatch_rejected` | 金额不符拒绝（mock 通道也保留） |
| `test_payment_callback.py::test_invoice_requires_paid_order` | 未支付不得开票 |
| `test_payment_callback.py::test_metrics_endpoint` | `/metrics` 可抓 |
| `test_privacy.py::test_retention_purge` | 留存到期清除 |
| `test_rbac_approval.py::test_role_permissions_seeded` | 角色权限种子（`*` / creator / buyer） |
| `test_rbac_approval.py::test_require_decorator_blocks_missing_permission` | `require()` 装饰器缺权 403 |
| `test_sync_lww.py::test_local_wins_with_higher_clock` | LWW 本地钟更大时本地胜出 |
| `test_rbac_bearer.py::test_rbac_admin_can_refund` | admin（`*`）放行、非 403 |

（上表 13 行，其中 `test_e2e.py::test_health` / `test_create_order` / `test_import_search` 已并入 1/2/20/21 的"另"列，故非矩阵内的净补充为 13 个用例。）

## 三、本清单带来的 3 处代码修正（不是为了让测试通过而改测试）

1. **`app/providers/wechat.py`**：`serialization.load_pem_x509_certificate` → `x509.load_pem_x509_certificate`
   （手册 Errata 7，真实通道必抛 AttributeError，mock 分支测不出来）
2. **`app/registration.py`**：`registration_id = REG-sha256(dataset_id:fingerprint)`
   原先只哈希 fingerprint，导致内容相同的两个数据集登记时撞 `dataset_registrations.registration_id` UNIQUE
3. **`app/compliance_api.py`**：门禁补齐 realname / rule / payment 三类 blocker；
   `pack verify` 由"永远 true"改为真校验（文件存在 + sha256 == manifest_hash + manifest.json 可读）

## 四、新增能力（架构师"立即可做"配套）

| 项 | 落点 | 实测 |
|---|---|---|
| `GET /api/providers/status` | `app/providers/status_api.py` + `app/providers_status_api.py` 装载壳 | 9 个通道 provider/mode/configured/ready |
| `GET /api/tasks/registered` | `app/tasks_api.py` | count=4 running=4 |
| RBAC 真实拦截 | `app/rbac.py::require_dep` + `app/finance_api.py`（`/api/finance/refund`、`/api/finance/settle`） | creator → 403，admin → 放行，无凭据 → 401 |
| doctor 版本检查 | `scripts/doctor.py` | 3.12.10 → `[OK]`，<3.11 FAIL、≥3.13 WARN |
| 勘误独立文档 | `docs/HANDBOOK_ERRATA.md`（Errata 1–7） | — |

## 五、切片 3–5 追加用例（22 项之外）

| 用例 | 对应切片 | 覆盖点 |
|---|---|---|
| `test_tasks_registry.py::test_tasks_registered_count` | 3 | 注册表 ≥7 项且名字齐全 |
| `test_tasks_registry.py::test_every_task_target_importable` | 3 | 每个 target 可导入且可调用（防止启动时才炸） |
| `test_tasks_registry.py::test_outbox_drain_and_anchor_retry_are_callable` | 3 | `drain_once()` / `anchor_pending()` 形状正确 |
| `test_tasks_registry.py::test_tasks_endpoint_shape` | 3 | HTTP 返回 count/tasks/started |
| `test_2fa_flow.py::test_2fa_enroll_verify_login` | 4 | enroll → verify → 无 totp 401 → 带 totp 200 |
| `test_2fa_flow.py::test_2fa_disable_requires_code` | 4 | 关闭必须验码，关闭后可无 totp 登录 |
| `test_password_reset.py::test_password_reset_revokes_all_sessions` | 4 | 改密吊销全部会话、token 一次性 |
| `test_password_reset.py::test_reset_request_hides_unknown_email` | 4 | 不暴露账号是否存在 |
| `test_search_query.py::test_build_match_query_is_fts_safe` | 5 | 中文/标点/FTS 关键字不触发语法错 |
| `test_search_query.py::test_chinese_query_hits_chunk` | 5 | 中文整句可检索、文件名前缀可命中 |

## 六、仍未覆盖（阶段 B 剩余）

- 切片 3：`/api/tasks/registered` 已通，但 7 个任务只注册了 4 个（手册 TASKS 仅 4 项，其余 3 个待确认归属）
- 切片 4：2FA 全流程（enroll → verify → 登录带 totp）、密码重置邮寄（缺 SMTP）
- 切片 5：`login.html` 与 `/api/ask` 的浏览器端联调截图
- 切片 6：WS 两浏览器互见、DHT 跨机 lookup、`aiortc` 真串流（现为 WS 中继 mock）

## 三、v3 新增用例（切片 6 / 切片 4 尾巴，16 个）

| 文件 | 用例 | 覆盖 |
|---|---|---|
| `test_compute_chain.py` | test_dispatch_runs_and_reports / test_payload_is_json_not_bare_string / test_dispatch_without_provider_returns_reason / test_report_unknown_job_404 | 算力 dispatch→report、payload 修复、无人接单、404 |
| `test_ws_world.py` | test_two_clients_see_each_other / test_token_guard_rejects_wrong_token / test_session_ticket_must_match_world / test_closed_session_cannot_connect | 实时通道互见、4401/4403、房间清空 |
| `test_backup_codes.py` | test_issue_requires_totp_when_enabled / test_backup_code_login_is_one_time / test_rotation_invalidates_old_unused_codes / test_disable_clears_backup_codes | 备份码签发、一次性、轮换、关闭清空 |
| `test_stepup.py` | test_password_change_without_2fa / test_password_change_requires_step_up_when_2fa_on / test_password_change_rejects_wrong_old / test_finance_refund_requires_step_up | 改密与退款 step-up 全部分支 |
| `test_stream_session.py`（并入 ws 用例） | 会话签发 / 校验 / 计费幂等 | 串流 mock 生命周期 |

## 四、v4 新增用例（P1 工单 SLA，9 个）

> **R246（2027-01-02）已整体删除工单与值班表功能**：`app/tickets_sla.py`、`app/oncall.py`、`app/oncall_api.py`、
> 六个 `/api/admin/tickets*` 接口、`tests/test_ticket_sla.py`、`tests/test_notify.py`、`tests/test_oncall.py`
> 以及前端「工单」页全部移除，替身用例见 `tests/test_r246_no_ticket_feature.py`。以下四/五/六三节仅作历史记录。

| 用例 | 覆盖 |
|---|---|
| `test_create_ticket_sets_policy` | 各优先级建单落对应 SLA 窗口、字段回显 |
| `test_detail_exposes_state` | `GET /{id}` 暴露 sla state（剩余秒/进度/级别名） |
| `test_internal_note_does_not_count_as_first_response` | 内部备注不推进首响 |
| `test_warning_event_once_then_breach_escalates` | 临近提醒只发一次 → 超时升 L1 |
| `test_resolution_breach_escalates_l2_then_l3` | 解决线超时 L2、再超一窗 L3 |
| `test_closed_ticket_not_escalated` | 已关闭工单不升级 |
| `test_summary_and_assign` | 汇总字段与指派接口 |
| `test_ticket_detail_404` | 不存在工单 404 |
| `test_policy_table_self_consistent` | 策略表自洽（响应 < 解决、四档齐全） |

合计：**69 passed**（v3 的 60 + 本组 9）。

## 五、v5 新增用例（SLA 站内通知，4 个）

| 用例 | 覆盖 |
|---|---|
| `test_breach_and_escalate_notify_ops_once` | 超时 + 升级各发一条，连扫两次不重复 |
| `test_warning_notification_single_shot` | 临近提醒只发一次，初始未读 |
| `test_read_endpoints_and_summary` | 列表 / 计数 / 单条已读（幂等）/ 全部已读 / summary.notify |
| `test_notify_is_per_user` | 多值班人各得一份，A 已读不影响 B |

合计：**73 passed**（v4 的 69 + 本组 4）。

## 六、v6 新增用例（值班表 + 通知保留期，4 个）

| 用例 | 覆盖 |
|---|---|
| `test_escalation_auto_assigns_oncall_and_notifies` | 命中班次自动派单 + `assigned` 事件 + 派单通知，重复扫单不重复 |
| `test_expired_or_missing_shift_leaves_ticket_unassigned` | 班次过期只升级不派单 |
| `test_roster_endpoints` | 建/查/删、422 非法级别、403 非 admin、404 重复删 |
| `test_notification_retention_purge` | 90 天前的通知被清、当天保留 |

合计：**77 passed**（v5 的 73 + 本组 4）。

## 七、v7 新增用例（修复实施单 v1.1，任务 1–8，6 个）

| 用例（`tests/test_fix_1_8.py`） | 覆盖 |
|---|---|
| `test_auth_middleware_blocks_unauthenticated` | 有 token 时未带凭据 401，`X-LAN-Token` 与 `Bearer` 均 200，`/api/health`、`/metrics` 放行（任务 1+6） |
| `test_collections_rule_json_is_valid_json` | `rule_json` 落库后可 `json.loads` 还原（任务 2） |
| `test_batch_tag_undo_is_one_time` | batch_tag 撤销成功、第二次调用 `expired_or_invalid`、`file_tags` 归零（任务 2） |
| `test_contract_sign_and_verify_both_paths` | 签署走 esign_api，`/api/esign/.../verify` 与 `/api/contracts/{cid}/verify-signature` 双路径 valid（任务 3） |
| `test_compliance_pack_create_and_verify` | 证据包生成 + zip 摘要与包内 manifest 摘要双校验（任务 4） |
| `test_backup_encrypt_excludes_keys` | 加密备份可解密还原，且 `keys/`、`backups/` 不入包（任务 5） |

合计：**83 passed**（v6 的 77 + 本组 6）。验收矩阵同步 22 → **25 项**（新增 FIX-1/2/3 三行）。
