# 修复实施单 v1.1 回执（任务 0–8）

- **执行日期**：2026-12-19
- **执行人**：Doubao（开发执行方）
- **仓库**：`D:\wasily-work\ai-workbench`（Python 3.12.10，FastAPI + SQLite）
- **结论**：DoD 全绿 —— `import failed: []`、`missing: []`、`orders missing: []`、`pytest -q` **83 passed**、验收矩阵 **25/25**、`run_all_checks.ps1` **ALL PASS**

## 0. 前置检查与备份

| 项 | 结果 |
|---|---|
| 依赖 `prometheus_client` / `cryptography` / `fastapi` / `pytest` | 全部可导入 |
| `orders` 缺失列 | `[]` |
| 6 张证据包依赖表 | `payments`(1) / `realname_verifications`(0) / `compliance_packs`(0) / `rule_acceptances`(0) / `contracts`(0) / `compliance_snapshots`(1) 全部可查 |
| `compliance_packs.manifest_hash` / `zip_path` | 已存在 |
| `operation_log.undo_token` / `payload_json` / `expires_at` | 已存在 |
| 迁移基线 | 51 条已应用，0 待执行；表 89 个 |
| **DB 备份（强制）** | `C:\Users\Administrator\.ai-workbench\index\metadata.db.bak.20261219_172021`（565,248 字节） |

> 注：该仓库此前不是 git 仓库（实施单默认"干净 git 状态"）。已补 `.gitignore` 并 `git init`，先提基线
> `970ef28 chore(workbench): baseline before fix 1-8 (51 migrations, 77 passed)`，再按任务逐个 commit。

## 1 + 6. 鉴权中间件与指标中间件顺序

- `app/metrics.py` 重写为 `install(app)` 形式挂 Starlette 中间件；`ASK` 标注 `reserved / 未实现`；path 标签高基数问题注明"生产应改路由模板，本期不做"。
- `app/main.py`：先 `install_metrics(app)`、再 `install_auth_middleware(app)` —— Starlette 后注册者在外层先执行，未认证请求在进入业务与计数前就被 401。
- **顺手修掉的真 bug**：`app/auth_middleware.py` 白名单里原有前缀 `"/"`，`startswith("/")` 等价于**全放行**，鉴权从未真正生效。现改为前缀列表不含 `"/"`，单独判定 `path == "/"` 与 `path.endswith(".html")`。
- 实测（`WORKBENCH_API_TOKEN=s3cret`）：`/api/admin/approvals` 无凭据 → 401；`X-LAN-Token` 与 `Authorization: Bearer` 均 → 200；`/api/health`、`/metrics` 仍 200；`/metrics` 出现 `wb_requests_total`，且不含 `status="401"` 的 admin 路径样本（证明在计数前已拦）。
- commit：`20093bb fix(workbench): task1+6 auth before metrics`

## 2. collections / batch / anchor 三处小修

- `collections_api`：`rule_json` 由 `str(dict)` 改为 `json.dumps(..., ensure_ascii=False, sort_keys=True)`，回读 `json.loads` 通过。
- `batch_api`：`batch_undo` 增 `batch_tag` 分支（按 payload 的 ids+tags 删 `file_tags`）；撤销成功后 `UPDATE operation_log SET expires_at=datetime('now')`，token 一次性。实测第二次撤销返回 `ok:False / expired_or_invalid`，`file_tags` 残留 0。
- `anchor.py`：`anchor_snapshot` / `anchor_pending` 的锚定回执真正 `UPDATE compliance_snapshots SET signature=json.dumps(receipt)` 落库（原先是无作用的赋值），`anchor_pending` 写库与事务合并；`verify_receipt` 通过。
- commit：`f6cc15f fix(workbench): task2 collections/batch/anchor`

## 3. 合同签署统一到 esign_api

- `contracts_api.sign` 不再自造签名，改走 `esign_api.create_contract` → `esign_sign_contract`；新增 `GET /api/contracts/{cid}/verify-signature`，内部复用 `esign_api.verify_contract`，回带 `sign_status / cert / ts`。
- 实测：`POST /api/contracts/sign {"order_id":16}` → `ok:True, contract_id:1, sign_status:signed`；`/api/esign/contracts/1/verify` 与 `/api/contracts/1/verify-signature` 均 `valid:True`。
- commit：`9801958 fix(workbench): task3 unify contract signing on esign`

## 4. 合规证据包（真 zip + 双哈希）

- `compliance_api` 真正打包 zip：`manifest.json`、`manifest.sha256.txt`、`order.json`、`contract.json`、`rule_acceptances.json`、`realname_verifications.json`、`payments.json`。
- **口径修正（实施单原稿缺陷）**：原稿把 `manifest` 字节的 sha256 写进 `manifest_hash`，但 verify 时拿 **zip 文件** 的 sha256 与之比较，必然 `hash_mismatch`。现为双校验：
  - `compliance_packs.manifest_hash` = **zip 文件** sha256（防改包体）；
  - `manifest.sha256.txt` = `manifest.json` 字节 sha256（包内自校验，防改 manifest）。
  - verify 两道都过才 `valid:True`，返回 `manifest_hash`（zip）、`manifest_sha256`（manifest）、`order_id`。
- 实测：`POST /api/compliance/packs {"order_id":16}` → id=1、zip sha256 `2b3e1024…735840`；verify → `valid:True`、manifest sha256 `89363377…6704ee`；gate 返回 `["rule_unconfirmed","realname_unverified","payment_unpaid"]`。
- commit：`c97edbe fix(workbench): task4 compliance pack packaging`

## 5. 备份加密

- `app/backup_enc.py`：`_load_key()` 优先 `BACKUP_ENCRYPTION_KEY`（base64，必须解出 32 字节，否则抛 `ValueError`），否则 `~/.ai-workbench/keys/backup.key`（首次自动生成）。
- `tar.add(..., filter=_exclude_filter)`：路径任一节为 `keys` 或 `backups` 即跳过 —— 密钥与旧备份不再进入备份包。
- 解密侧补 `extractall(..., filter="data")`（py3.12+），避免 3.14 默认行为变更告警。
- 实测：造 `index/metadata.db` + `keys/secret.key` + `backups/old.bak` → 加密后包内仅 `index/metadata.db`，解密可还原；AES-256-GCM（12 字节 nonce + 密文）。
- commit：`55891c7 fix(workbench): task5 backup encryption env & exclude keys`

## 7. 盲区核对

### 7.1 模块导入与路由（`import failed: []`）

- 19 个模块 `tasks_boot / rbac / stepup / twofa / tickets_sla / payments / payments_api / refund / settlement / scanner / parsers / outbox / watcher / retention / sync_api / sync_lww / relay_api / ws_api / ws_world` 全部导入成功。
- 路由存在性（OpenAPI 共 126 条路径，抽查 5 条全部命中）：`/api/auth/login`、`/api/admin/tickets/sla/summary`、`/api/compliance/packs/verify`、`/api/notifications`、`/api/esign/contracts/{contract_id}/verify`。

### 7.2 表 / 列核对（`missing: []`，24 组）

`users.birthdate/is_minor/guardian_consent_at`、`notifications.dedupe_key`、`contracts.signature_value/signer_cert/timestamp_token`、`invoices.red_flush_no/red_flushed_at/red_flush_reason`、`compliance_packs.manifest_hash/zip_path`、`compute_disputes.diff/resolver_id`、`operation_log.undo_token/payload_json/expires_at`、`captures.client_capture_id`、`capture_keys.client_capture_id`、`crdt_orset_state.adds/removes`、`data_assessments.report_hash/conclusion`、`realname_verifications.id_hash/consent_given` —— **全部已存在，无需 `052_*.sql`**，迁移仍为 51。

## 8. 测试与文档

- 新增 `tests/test_fix_1_8.py`（fixture `fix_client`，6 个用例）：鉴权、collections JSON、batch_tag 一次性撤销、合同双路径验签、证据包双哈希、备份排除 keys。
- 验收矩阵 `scripts/acceptance_matrix.py`：22 → **25 项**，新增 FIX-1 / FIX-2 / FIX-3。
- `docs/ACCEPTANCE_COVERAGE.md` 增第七节（v7 用例表，合计 83 passed）。
- `docs/ENV_REFERENCE.md`：`BACKUP_ENCRYPTION_KEY` 写明优先级与生产要求；`SMTP_*`、`COMPUTE_AUTO_BILL`、`OFFSITE_BUCKET`、`STREAM_MODE`、`MOCK_CALLBACK_SECRET` 标注 **预留 / 未实现**。

### 验收结果

| 项 | 结果 |
|---|---|
| `pytest -q` | **83 passed**（基线 77 + 6） |
| 验收矩阵 | **25/25 PASS** |
| `run_all_checks.ps1` | **ALL PASS**（迁移 51 / 表 89 缺失 0 / doctor OK / 83 passed / 25/25） |
| 服务 | `http://127.0.0.1:8000/api/health` → `{"ok":true,"schema_versions":51}` |

## 第 10 节 遗留项登记（8 项）

| # | 项 | 状态 | 说明 |
|---|---|---|---|
| 1 | `OFFSITE_BUCKET` 异地备份推送 | 未实现 | 本地加密备份已通，异地仅留变量 |
| 2 | `COMPUTE_AUTO_BILL` 自动出账 | 未实现 | 仅有 `compute_disputes` 争议登记 |
| 3 | `MOCK_CALLBACK_SECRET` 回调签名密钥 | 未实现 | 回调仅校验时间窗与签名结构 |
| 4 | SMTP / 短信通道 | 未实现 | 通知走站内 `notifications` 表 |
| 5 | 8 家支付 / 合规通道切 real | 未实现 | 需真实商户凭据，当前全 mock |
| 6 | WebRTC 真串流 | 未实现 | 需 `aiortc` + STUN/TURN |
| 7 | WebSocket 跨机互见 | 未验证 | 需第二台机器联调 |
| 8 | `/metrics` path 标签高基数 | 已登记 | 生产应改路由模板，本期不做 |

## 已知取舍与其他

- **git 仓库为本轮新建**：仓库原非 git 仓库，为满足"每任务一个 commit"由执行方 `git init`；若不需版本历史，删 `.git` 目录即可回退。
- **任务 4 哈希口径与实施单原稿不同**：见第 4 节，已在 `compliance_api.py` 模块 docstring 写明，回执即同步口径。
- **`esign_callback` 仍在 `compliance_api.py`**：本期未迁移，接口路径不变。
- 运行期验证数据：`collections` 一条 `fix_check`、`compliance_packs` id=1 及其 zip、`contracts` id=1、`anchors/` 下 receipt，按"验证数据用完清空"的既有口径可随时清理。
- commit 序列：`970ef28`（基线）→ `20093bb` → `f6cc15f` → `9801958` → `c97edbe` → `55891c7` → 本轮（测试/文档）。
