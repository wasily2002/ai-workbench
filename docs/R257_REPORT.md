# R257 — 发票作废（合规口径修正）+ 数据目录搬到 D 盘

两件都执行完了：合规清单里那条「3 张缺买方税号」的缺口不是补录能解决的（详见下），本轮把口径修对并补上「作废」功能；
数据目录已整目录搬到 D 盘，C 盘压力解除。

## 一、发票：补上「作废」，并把合规统计口径修对

### 先看真相

库里 7 张中国蓝票里，缺买方税号的是这 3 张：

| id | 票号 | 状态 | 来源 |
|---|---|---|---|
| 1 | INV06A98730AB60 | issued | 2026-12-19 的 `ref_id=demo` 演示订单，无买方名、无金额 —— 历史导入路径留下的样例票 |
| 6 | INVIDEM37 | red_flushed | 演示订单 37（ref_id=demo），已冲红 |
| 8 | INVIDEM38 | red_flushed | 演示订单 38（已退款），已冲红 |

结论：**没有一张是真实业务票**，也没有可补的买方税号（买方都是 `buyer1` / `b` 这种占位）。
硬填一个 9131… 的号码进去才是造数据。

### 两个修法

1. **口径修正**（真 bug）：合规统计原来把 `status='red_flushed'` 的蓝票也算进「必须补买方税号」——
   票都冲红作废了还报缺口，等于让财务去补一张不存在的票。
   现改为只统计 `doc_type='blue' AND status='issued'`（`app/finance_center.py`）。
2. **补上「作废」**（中国口径缺失的功能）：
   - 迁移 `124_invoice_void.sql`：`invoices` 新增 `void_reason` / `voided_at` + `(jurisdiction,status,doc_type)` 索引。
   - `invoice_doc.void_invoice()`：红字票不能作废（要作废原蓝票再重开）、已红冲的票拒绝作废（两套口径不能同时用）、
     必须写原因（≥2 字）、幂等重复调用不报错；**票号保留不复用**，票面留档。
   - `POST /api/invoices/{id}/void`；财务页发票行新增「作废」按钮，弹的是**工作台内的居中窗**
     （复用红冲那个弹层，标题/说明/按钮文案随模式切），弹层里写明「作废 ≠ 红冲」的区别。
   - 界面状态词沿用已有映射：`void → 已作废`；发票汇总里也出现「已作废」一行。

### 落地数据

发票 `INV06A98730AB60`（id=1）已按作废处理，原因写的是：
「2026-12-19 演示订单（ref=demo）生成的样例票，从未实际开具，按作废处理」。

财务页现状：**合规清单 12 项「全部满足」**（专票买方税号一栏：中国蓝票 2 张，缺 0 张）。

### 测试

`tests/test_r257_invoice_void.py` 6 passed：票号保留、必须写原因、红冲票/红字票拒绝作废、幂等、
合规统计不计作废与已冲红（用库里的有效张数对账，防「恰好相等」）、前端必须有作废入口与「票号不复用」说明。
发票/财务/退款族一起跑：**36 passed**。

## 二、数据目录搬到 D 盘

- 现状：`C:\Users\Administrator\.ai-workbench` 共 **568 MB**（库 333 MB + 备份 + 邮件附件等），C 盘只剩 300–800 MB。
- 做法（全部离线进行，服务先停）：
  1. `robocopy /E` 复制到 `D:\ai-workbench-data`（497 文件 / 568.47 MB，0 失败）；
  2. 校验副本：`PRAGMA integrity_check = ok`、`mail_msgs 180`、`chain_blocks 3`、`chain_addresses 1`、`invoices 15`、schema 到 `124`；
  3. 旧目录用 `robocopy /MOVE` 搬到 `D:\wb-backup\r257-oldC\ai-workbench` 归档（**没有删，随时可取回**）；
  4. 设用户级环境变量 `WORKBENCH_WORKSPACE=D:\ai-workbench-data`；
  5. `scripts/launch.ps1` 里加默认值兜底：没设环境变量且 `D:\ai-workbench-data` 存在就用它 ——
     以后双击桌面「AI Workbench」不会再回落到 C 盘。
- 重启后核验：`/api/health` 里 `db` 已是 **`D:\ai-workbench-data/index/metadata.db`**，
  `schema_version 124`、`degraded:false`、`routers_failed:[]`；链仍是 `height 3`、门牌号 1、汇率 13 个真实源；18 万→180 封邮件全在。
- 结果：**C 盘可用从约 880 MB 涨到 1374 MB**（旧目录 568 MB 已移走）。

## 三、遗留

- `D:\wb-backup` 现在躺着三轮备份（r252 / r253 / r257-oldC），合计约 1.5 GB。确认新目录跑顺后可以清掉 r252、r257-oldC。
- 链上门牌号 `wasily@wb` 已登记，但 `compliance_filing` 的 `filing_no` 仍空 —— 要等属地网信办备案号回来再回填。
