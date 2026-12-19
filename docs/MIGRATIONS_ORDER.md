# 迁移顺序

| 区间 | 内容 |
|---|---|
| 001 | settings / blobs / files / file_versions |
| 002 | tags / file_tags / collections |
| 003 | chunks / chunks_fts / files_fts / embeddings |
| 004 | captures / capture_keys |
| 005 | history_entries / events |
| 006 | outbox / jobs |
| 007 | shares / assets |
| 008 | operation_log / audit_log / callback_log / mcp_call_log |
| 009 | worlds / world_sessions / universe_worlds |
| 010 | effect_packages / effect_licenses / effect_orders |
| 011 | datasets / dataset_files / dataset_licenses / dataset_orders / dataset_ledgers / compute_jobs |
| 012 | orders / payments |
| 013 | contracts |
| 014 | realname_verifications |
| 015 | platform_rules / rule_acceptances |
| 016 | invoices |
| 017 | compliance_snapshots / compliance_packs |
| 018 | revenue_splits |
| 019 | nodes / sync_queue / sync_cursors |
| 020 | users / roles / user_roles |
| 021 | 索引 |
| 022 | 角色种子数据 |
| 023 | 设置种子数据 |
| 024 | 就绪标记 |
| 025-028 | 预留空迁移（保持编号对齐） |
| 029 | 支付宝回调字段 |
| 030 | 分账批次与对账 |
| 031 | 退款红冲 |
| 032 | 隐私留存 |
| 033 | RBAC / 审批 / 举报 / 工单 |
| 034 | LWW 同步 |
| 035 | 算力市场 |
| 036 | 登录会话与审计 |
| 037 | 数据集登记 |
| 038 | 算力争议 |
| 039 | 公证字段 |
| 040 | 算力协议字段 |
| 041 | CRDT 同步 |
| 042 | 邮箱与密码重置 |
| 043 | 许可快照与令牌 |
| 044 | 举报/工单流转 |
| 045 | 未成年人保护 |
| 046 | 重要数据评估 |
| 047 | 两步验证 |

合计 47 个文件，编号连续无缺号（`scripts/check_migrations.py` 校验）。
