# R246：工单整套删掉（不是撤下，是删干净）

你说「工单没意义」，所以这一轮按**真删**做：页面、接口、后台任务、前端入口、值班表、测试一并移除，不留「撤下但点得开」的半套东西。

## 删了什么

| 层 | 删掉的东西 |
| --- | --- |
| 后端模块 | `app/tickets_sla.py`（SLA 计时/升级/汇总，272 行）、`app/oncall.py`（值班表）、`app/oncall_api.py`（4 条值班接口） |
| 接口 | `/api/admin/tickets`（列表/建单）、`/api/admin/tickets/{id}`（详情/指派/回复/关闭）、`/api/admin/tickets/sla/summary`、`.../sla/sweep`、`/api/admin/oncall*`、`/api/oncall/current` —— 现全部 **404** |
| 后台任务 | `ticket_sla_sweep` 从 `tasks_boot.TASKS` 摘掉，注册表 8 项（原 9 项），不会再有一个线程天天扫不存在的表 |
| 前端 | 旧外壳 `web/app.html` 左侧「工单」入口 + 整个工单视图（新建/回复/关闭/详情）；`web/admin.html` 工单面板；状态页 `hud/status.html` 的「工单 SLA」整张卡（含 `loadSla()` 与 6 行明细） |
| 测试 | `tests/test_ticket_sla.py`、`tests/test_notify.py`、`tests/test_oncall.py` 删除；新增 `tests/test_r246_no_ticket_feature.py` 钉住「删干净」这件事 |
| 取证脚本 | 只服务工单的 `scripts/r203_be.py` 删除 |

**值班表为什么一起删**：它唯一用途是 SLA 升级后自动派单给「此刻在班」的人，工单没了它就是一张没人看的班次表。如果你以后想要「今天谁在班」这种独立排班看板，说一声，我按排班功能重做（不是这套）。

## 对账差异怎么办（R203 建的那个功能没有丢）

以前差异是「开一张工单」再在处理台里处置，工单删除后改成**差异记在对账记录本身**：

- `reconcile_batch()` 判出差异 → 记录状态置 `diff`，同时给运维发一条站内信（`ref_type=settlement_recon`，去重键 `settle:<批次>:diff`），同一批次已有未处置差异就不再重复提醒；
- 处理台的四个动作（以我方账为准 / 以通道账为准 / 打回重推 / 挂账不处理）照旧，只是不再「关闭关联工单」，处置信息直接写回 `settlement_reconciliations`；
- 统计口径 `open_reconcile_tickets` 换成 `open_diff_recons`（未处置差异记录条数），前端文案同步改成「差异记录 / 严重度」，不再出现「工单」二字。

## 取证（8057 实机）

- 五个老接口：`/api/admin/tickets`、`/api/admin/tickets/1`、`/api/admin/tickets/sla/summary`、`/api/admin/oncall`、`/api/oncall/current` → **全部 404**。
- 后台任务：**8 项注册 / 8 项运行中**，名单里无任何 ticket 任务（`no_ticket_task = true`）。
- 状态页实拍：左侧导航 **208 px** 在、六张卡（服务本身/后台任务/外部通道/实时通道/二次验证/原始返回），**页面文本里已经搜不到「工单」**，`sla` 卡元素不存在。
- 测试：新增 5 例全绿；全量口径下既有两条 AI 回复断言仍失败（与本轮无关，与历轮同因）。

## 库里还留着的东西（刻意没动）

- `tickets` / `ticket_replies` / `ticket_events` / `oncall_roster` 四张表与它们的历史迁移（`033`/`044`/`049`/`051`）**保留**：迁移是追加式历史，删文件会让 `schema_guard` 与旧库对不上。代码已不读不写这四张表，等于死表。
- `docs/R203_REPORT.md`、`docs/STATUS_REPORT.md`、`docs/HANDBOOK_ERRATA.md`、`docs/RECEIPT_*` 等历史报告保留原样（STATUS_REPORT / HANDBOOK_ERRATA 顶部各加了一行「R246 已删除」的说明，避免按老文档找代码）。
- `docs/API_INDEX.md`、`README.md`、`docs/PERMISSIONS.md`（含 `admin:ticket` 权限点）、`site/` 里的三处文案已同步改掉。
- 要不要**物理清表**（`DROP TABLE tickets/ticket_replies/ticket_events/oncall_roster`）由你定：这是不可逆动作，我不会自己动；你说清，我先备份库再删。

## 还欠着一件事

`web/` 下那批浅色独立页仍未收壳，其中 `app.html` 是旧外壳，菜单里「工作台概览」还挂着（本轮只删了里面的工单页）。下一轮默认就做「摘掉工作台概览 + admin/inbox/invoices 收进 hud」。
