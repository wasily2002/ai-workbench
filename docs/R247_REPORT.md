# R247 · 财务：国内与国外口径对齐

## 一句话

把工作台的「钱」从一张占位发票升级成一套能对得上两国规则的财务口径：**价内/价外分开算、税额按单据合计取整、跨境 B2B 反向征收、红冲开真负数红字票、外币按业务日汇率折本位币**，并在工作台里给出一个能自查的财务页（`/hud/finance.html`）。

## 为什么要重做（改之前的真实状态）

- `app/invoices_api.py`（80 行）：税率硬编码 6%，`tax = amount*0.06/1.06`；票号 `INV{random}`；PDF 是 `.txt` 占位；红冲只把状态改成 `red_flushed`，**票面上没有红字票、金额还是正数** —— 账和票两本账。
- 没有币种概念：`invoices.amount` 是 REAL，所有金额按「元」存，日元多两位假精度，科威特第纳尔少一位。
- 没有辖区概念：不管马来西亚还是沙特，都按 6% 算。
- 没有汇率：外币开票无法折本位币入账。
- 退款的红冲写在 `app/refund.py` 里，和开票接口各写一套。

## 这轮做了什么

### 1. 规则引擎 `app/tax_rules.py`（新增）

- **币种**：14 个（CNY/HKD/USD/EUR/GBP/AED/SAR/SGD/AUD/CAD 两位小数，JPY/KRW 零位，KWD/BHD 三位），`to_minor/from_minor/currency_unit` 全部按最小单位整数走。
- **辖区**：CN/HK/SG/JP/KR/US/EU/GB/AE/SA/AU 共 11 个，每个带税率表+适用说明、是否价内、发票必备字段、电子发票制度、单张限额、实务备注。
- **`split_tax()`** 是唯一算税入口：
  - 价内（中国、欧盟、日本、沙特…）：`net = round(gross/(1+rate))`，`tax = gross - net`；
  - 价外（美国）：`tax = round(net*rate)`，`gross = net + tax`；
  - **恒等式 `net + tax == gross` 用 assert 钉死**，差额吸收进税额，不会出现「一分钱对不上」。
  - 跨境 B2B（EU/GB/AE/SG）→ 必须填买方税号，否则 `buyer_tax_id_required`；税率归零 + 标 `reverse_charge`；
  - 中国跨境 → `export_zero_rated`（免抵退）；
  - 中国单张超 100 万元 → `invoice_limit_exceeded`。

> 这里踩了一个真坑并修掉：`amount_minor` 已经是最小单位整数，却按「币种小数位」又 quantize 了一次，于是 10600 分被算成 `9380.53` 元再 `int()` 截断 —— 净额+税额 ≠ 合计。现在取整到 1 个最小单位。

### 2. 汇率 `app/fx.py` + `fx_rates` 表（新增）

- `set_rate/get_rate/convert/list_rates/missing_for`；取「不晚于业务日」的最近一条，支持反向报价取倒数；`WB_BASE_CURRENCY` 默认 CNY。
- 迁移里种了 9 条演示汇率（USD 7.18 / EUR 7.76 / HKD 0.921 / GBP 9.05 / JPY 0.0478 / AED 1.955 / SAR 1.914 / SGD 5.34 / AUD 4.69，as_of 2027-01-02，source `seed:2027-01-02`）。

### 3. 迁移 `app/migrations/119_fin_tax_fx.sql`

`invoices` 加 18 列（jurisdiction/currency/tax_rate/net_minor/tax_minor/gross_minor/seller_tax_id/buyer_name/buyer_tax_id/invoice_code/doc_type/reverse_charge/fx_rate/fx_as_of/base_currency/base_amount_minor/compliance_json/red_of）+ 两索引；新表 `invoice_seq`（票号连续序，撞号等于废票）、`fx_rates`。

### 4. 开票内核 `app/invoice_doc.py`（新增，接口层与退款流程共用）

- **票号**：中国 `8 位代码-8 位号码`（代码 4+4、号码 8 位连续），国际 `INV-2027-000001`，红字票加 `R` 前缀，全部从 `invoice_seq` 自增。
- **红冲**：开一张**负数红字发票**（`doc_type='red'`、`red_of=原票 id`、net/tax/gross 全取负），原票转 `red_flushed`；中国必须有原因（`cn_red_flush_requires_reason`），幂等返回既有红票；兼容 R247 之前没有金额分列的历史票。
- **退款联动**：`app/refund.py` 与后台 `redflush_retry_task` 都改成调这个内核 —— 以前退款只改个状态，现在退一笔就真出一张红字票。

### 5. 接口

- `app/invoices_api.py`（重写）：`GET /api/invoices`、`POST /api/invoices/issue`、`POST /api/invoices/{id}/red-flush`、`GET /api/invoices/{id}/verify`（digest 覆盖 8 字段，并显式写明「只证库内未改动，真伪需上电子税局」）。
- `app/finance_center.py` + `app/finance_center_api.py`（新增）：`GET /api/finance/overview`、`GET /api/finance/tax/rules`、`GET /api/finance/tax/rule`、`POST /api/finance/tax/quote`、`GET|POST /api/finance/fx`、`POST /api/finance/fx/convert`；写汇率走 RBAC `finance:settle` + step-up。

### 6. 财务页 `hud/finance.html` + 导航「经营 › 财务」

五块，全部现算不缓存：手里有多少（群钱包/已收/已退/**未开票已收款**）、发票与红冲（辖区×币种汇总 + 开票表单 + 逐票红冲弹窗）、税率试算器、汇率维护、对账与合规清单。左侧导航常驻，红冲原因用工作台内弹窗（不用浏览器 `prompt`）。

## 口径对照（这轮落地的东西）

| 场景 | 之前 | 现在 |
|---|---|---|
| 中国境内开票 | 固定 6% | 默认 13%，可选 13/9/6/3/0，价内分离，net+tax=gross |
| 中国专票 | 不校验 | 缺买方税号给提示；超百万拒开 |
| 中国红冲 | 只改状态 | 开负数红字票 + 必须写原因 + 幂等 |
| 欧盟跨境 B2B | 6% | 反向征收：税率 0、必须 VAT ID、标 Reverse charge |
| 美国 | 6% | 价外计征，税率按州手填（默认 0 并提示 nexus/平台代收） |
| 日本 | 6% 带小数 | 10% 价内，JPY 零小数位，適格請求書字段提示 |
| 沙特/阿联酋/新加坡/澳洲/英国/香港/韩国 | 6% | 各自税率、ZATCA/TRN/GST/MTD/VAT/无增值税口径与必备字段 |
| 外币开票 | 不支持 | 按业务日汇率折本位币，汇率与折算额写进票面 `compliance_json` |

## 验收

- 新增 `tests/test_r247_finance.py`（18 例）：价内/价外恒等式、中国默认 13% 且净额是整数分、日元零小数、科威特三位、欧盟反向征收缺税号报错、出口零税率、百万限额、未知辖区、开票+红冲+幂等+负数票、重复开票幂等、未付款不开票、外币折算落库、汇率换算、试算/规则/总览结构。
- `tests/test_refund_idempotent.py` 按新口径改写（红冲=负数红字票）；`tests/test_hud_shell.py` PAGES 增加 `finance`，导航必须含 `finance.html`。
- 实机取证（8059 端口，独立工作区 `D:\wbshots\r247ws`）：
  - `docs/screenshots/r247-a-finance.png` 财务页总览（现金 1,864/2,000/300、六行辖区汇总含负额红字票、票号已连续）
  - `docs/screenshots/r247-b-tax-eu.png` 欧盟跨境 B2B → 税率 0.00%、Reverse charge
  - `docs/screenshots/r247-c-tax-cn.png` 中国 1060 元 → 净 938.05 + 税 121.95 = 1,060.00
  - `docs/screenshots/r247-d-compliance.png` 对账平 + 七项合规清单全满足
- 接口自检 `scripts/r247_audit.py`（8059 在跑时）：**13/13 通过**（CN 938.05+121.95=1060.00、默认 13%、EU 缺税号 400、反向征收 0%、JPY 零小数、US 价外 8.25、汇率 100 USD→71,800 分、overview 结构、11 辖区）。
- 全量 `pytest tests -q` = **905 passed / 38 failed**（38 条为 R246 时已核过的环境依赖既有失败，`git stash -u` 复跑同样 38 条；比 R246 的 886 passed 多 19 条＝本轮 18 例 + 改写后的退款幂等 1 例）。

## 诚实的边界

- 税号格式没做正则校验（各国规则差异大且变更频繁，本机只校验「有没有填」）。
- 电子发票没有真接入税局：`INVOICE_PROVIDER=mock` 时只写本地单据文本；ZATCA Fatoora 上报、Peppol/InvoiceNow 传输、中国数电票开票接口都只是字段位与提示，不是真通道。
- 汇率是种子演示值，未接真实汇率源（见报告末尾待拍板项）。
- 出口退税只到「零税率 + 留凭证」提示层，免抵退计算未做。
- 迁移没有 DROP 任何老列，`invoices.amount/tax`（REAL）继续双写，老页面仍可用。

## 下一轮候选（按用户历史偏好排序）

1. `web/` 下浅色独立页收壳（`app.html` 的「工作台概览」还挂在菜单里）——R246 起就排着。
2. 汇率接真实源（或明确改成纯手工维护 + 提醒）。
3. 多币种开票 + 出口免抵退细化。
4. 库表 `tickets/ticket_replies/ticket_events/oncall_roster` 死表清理（等用户点头）。
