# R253 — 四张死表物理清表；「工作台概览/浅色独立页」核对为已完成

## 一、四张死表：已 DROP（先备份）

- 新迁移 `app/migrations/123_drop_dead_tables.sql`：`DROP TABLE IF EXISTS ticket_events / ticket_replies / tickets / oncall_roster`，
  并清掉 `idx_tickets_sla`、`idx_ticket_events`、`idx_oncall_window`、`idx_tickets_ref` 四个索引。
- **为什么追加迁移而不是删 033/044/049/051/108**：迁移是带版本号的账本。删历史文件会让老库
  `schema_migrations` 与新库对不上（校验计数、pending 判定都会打架）。追加一条「删除迁移」后，
  新库走「先建后删」、老库只跑删除，两边最终表集合一致。
- 用户库实测：迁移 `123` 已应用，`ticket%` / `oncall%` 表 **0 张**、索引 **0 个**，
  `PRAGMA integrity_check = ok`，`mail_msgs` 仍 180 行（数据无损）。
- `settlement_reconciliations.ticket_id` 这一列**保留不动**：它只作历史留痕，对账差异单现在自己落
  `settlement_reconciliations`，R246 起不再回写工单。
- 健康检查：`schema_version:"123"`、`schema_applied:122`、`schema_expected:122`、`schema_pending:[]`、`degraded:false`。

### 备份（本轮遇到一次真实故障，值得记下）

- 原计划把备份写 `C:\Users\Administrator\.ai-workbench\index\backup-r253\`，结果失败两次：
  `Copy-Item: 句柄无效` → 换 sqlite `backup()` API → `database or disk is full`。
- 真相：**C 盘只剩 50 MB**（工作台库 333 MB 就在 C 上）。处置：先把我上一轮建的
  `index\backup-r252\`（317 MB）整体搬到 `D:\wb-backup\r252\index-backup-r252\`，C 盘回到 373 MB；
  再用 sqlite backup API 在 D 盘做一致性快照：
  `D:\wb-backup\r253\metadata-20270102-215257.db`（317.8 MB，已建表校验通过）。
- 之后再停 8010 → 跑迁移 123 → 重启。没有在「半空间」状态下对用户库做任何写操作。

## 二、「工作台概览」+ 四个浅色独立页：R251 就做完了，本轮只做核对

用户提到的 `web/app.html`（旧外壳）、`web/admin.html`、`web/inbox.html`、`web/invoices.html`
**已经不在仓库里**。现状核对：

| 老地址 | 结果 |
|---|---|
| `/static/app.html`、`/app.html` | 307 → `/hud/home.html` |
| `/static/admin.html` | 307 → `/hud/admin.html`（工作台版「审批与举报」，左导航常驻） |
| `/static/inbox.html` | 307 → `/hud/inbox.html` |
| `/static/invoices.html` | 307 → `/hud/finance.html` |

`web/` 现在只剩 `login.html / reset.html / offline.html`（公众路径，R251 已统一到蓝黑主题）与
`config.js / sw.js / theme.css / manifest.webmanifest`。`hud/nav.js` 里已经没有「工作台概览」这一项，
只剩第五组「系统」里的「审批与举报」「运行状态」等。所以这一项**没有返工，只是复述旧信息**。

## 三、验证

- `pytest tests\test_r253_dead_tables.py -q` → **3 passed**（迁移文件存在、新库无死表、代码不再拼这些表名）。
- `pytest tests\test_r246_no_ticket_feature.py tests\test_r252_chain_health.py tests\test_r251_shell.py -q` → **28 passed**。
- 新库从零建库 + 全量迁移（conftest 每个用例都跑一遍）无失败 → 123 在新库上也安全。

## 四、遗留 / 提醒

- **C 盘只剩 373 MB**（工作台库 333 MB 在 C，还要涨）。建议把工作台数据目录
  （`C:\Users\Administrator\.ai-workbench`）整体迁到 D 盘，或至少定期把备份挪走 —— 文件就落在 C 上，随时可能再撞满。
- 仍是待用户拍板的两件老账：汇率是否接真实汇率源；`hud/index.html`（驾驶舱 2D）/`micro.html`/`entity.html` 是否删。
