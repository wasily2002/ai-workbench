# R178 · 商业闭环：邮件接单 → 报价单 → 跟进 → 成交

本轮把「邮件」从能收发，推进到能跑单：**客户建档 → 询盘来信自动挂到商机 → 生成 xlsx 报价单 → 带附件真发出去 → 跟进到期提醒 → 成交/丢单看板**。全链路走真实 163 邮箱（`a-zheng314@163.com`），不是 mock。

## 1. 为什么不复用已有的 orders/invoices

库里 `orders`(30) / `invoices`(1) / `contracts`(1) / `pay_orders` / `payments` 是**平台内部数字商品交易**口径（`order_type/ref_id/ref_version/buyer/seller`），字段对不上对外接单（客户公司、工艺规格、报价有效期、交期）。硬塞会让两套语义互相污染，所以另起 `crm_*` 三张表。

## 2. 后端 `app/crm_api.py`（新）

三张表：

| 表 | 作用 | 关键列 |
|---|---|---|
| `crm_clients` | 客户档案 | name/company/email/phone/wechat/source/tags/note |
| `crm_deals` | 商机 | title/stage/amount/qty/spec/quote_no/quote_file/next_follow_at/last_in_at/last_out_at |
| `crm_events` | 时间线 | kind(create/quote/mail_in/mail_out/stage)/title/body/msg_id |

阶段五档：`inquire 询盘 → quoted 已报价 → followup 跟进中 → won 已成交 / lost 丢单`。

接口：

- `GET/POST /api/crm/clients`、`PATCH/DELETE /api/crm/clients/{cid}`
- `POST /api/crm/deals`、`PATCH/DELETE /api/crm/deals/{did}`、`POST /api/crm/deals/{did}/event`
- `GET /api/crm/deals/{did}` → `deal / client / events / mails / stages`
- `GET /api/crm/board` → 五列 + KPI + 客户数与商机数
- `GET /api/crm/followups?days=N` → 逾期与近 N 天要跟进的单
- `POST /api/crm/sync` → 按 `crm_clients.email ↔ mail_msgs.from_addr` 把来信挂到商机，`(kind='mail_in', msg_id)` 去重
- `POST /api/crm/deals/{did}/quote` → 生成 xlsx，返回编号/文件/金额/邮件草稿
- `POST /api/crm/deals/{did}/send` → 带附件真发，同时写一条 `folder='sent'` 让邮件页可见

报价单编号 `QT-YYMMDD-###`（当天流水），落在 `~/.ai-workbench/crm_quotes/`。xlsx 结构：标题合并单元格 → 单号/日期/客户/联系人/有效期 → 明细表（蓝底表头、序号项目规格数量单价金额）→ 合计（未税）/税额/价税合计 → 交期/付款/运输/备注 → 落款「报价方：AI 工作台 · 商务邮箱 a-zheng314@163.com」。

顺带扩了 `mail_api._smtp_send`：支持 `atts=[(filename, mime, bytes)]` 与 `html` 双段（纯文本仍保留），这样报价信在客户端里既能显示卡片式 HTML，也能被纯文本客户端读到正文。

## 3. 前端 `hud/crm.html` + `hud/crm.js`（新）

- 五列看板，列头带阶段色点、单数与金额小计；卡片显示标题、客户公司、金额、`今天跟进 / 逾期 N 天`、报价单号（逾期标红）。
- 右侧抽屉一站式做完四件事：改客户、改商机（阶段/金额/跟进日/规格/备注）、填报价明细并生成 xlsx、写邮件并带附件发出。
- 抽屉下半是时间线与「这个客户的来信」，来信直接点进 `mail.html?msg=`。
- 入口守四项主菜单不动：`nav.js` 的「更多入口」第一位加 **商机**，`mail.html` 右上加 **商机** 按钮。

## 4. 实测（真实邮箱，非 mock）

| 环节 | 实测结果 |
|---|---|
| 建客户 | `{"ok":true,"id":1}` 惠州精工五金（自测）/ 李工 / a-zheng314@163.com |
| 建商机 | VMC850 铝支架 200 件，6061-T6 阳极氧化，公差 ±0.05，下次跟进=今天 |
| 生成报价单 | `QT-261227-001.xlsx` 6.1 KB；3 项明细：200×38.5 + 1×1200 + 200×4.2 |
| 读回 xlsx 核对 | 未税 **9,740**、税额(13%) **1,266.20**、价税合计 **11,006.20** —— 与接口返回一致 |
| SMTP 真发 | `message_id = <179837894362.24536.12907507868721423755@163.com>`，附件 `QT-261227-001.xlsx` |
| IMAP 收回 | `added=2, total=177`（两次真发各一封），附件 `has_att=1` |
| 来信挂商机 | 首次 `linked=7`（客户邮箱=自己邮箱，历史自测信一并挂上），再跑 `linked=0` → 去重生效 |
| 看板 | 已报价 1 单 ¥11,006.2；KPI 在谈金额 ¥11,006.2 / 今天该跟进 1 个 |
| 邮件页 | 第一封即报价信，HTML 卡片正文「QUOTATION / 报价单号 · 价税合计」，附件 6.2 KB 可下载 |

## 5. 本轮修掉的 4 个问题

1. **`last_in_at` 被更早的信覆盖**：`SET last_in_at=?` 直接赋值，mails 按 `sent_at DESC` 遍历时后面的老信把最新时间冲掉（实测停在 13:04，而最新来信 13:40）。改成 `CASE WHEN last_in_at IS NULL OR last_in_at<新值 THEN 新值 ELSE last_in_at END`，复验 13:42:23 正确保留。
2. **`message_id` 返回空**：`smtplib` 不会回填 Message-ID。在 `_smtp_send` 构造时主动 `make_msgid(domain=账号域名)`，现在有真值可入库、可做去重键。
3. **报价单落款邮箱空**：「商务邮箱 」后面是空字符串（`CRM_SIGN_MAIL` 没设）。新增 `_sign_mail()`：env 优先，否则取 `mail_accounts` 第一条真实账号。
4. **看板第 5 列被切出视口**：`repeat(5,minmax(232px,1fr))` 在 1196px 可用宽度下 5×232+44=1204 溢出。改 `minmax(0,1fr)`，并在 ≤1280px 时降到 206px + 横向滚动；列体 `max-height:calc(100vh-268px)` 内部滚动。

## 6. 截图

| 文件 | 内容 |
|---|---|
| `r178-a-board.png` | 五列看板全在视口内，KPI 在谈 ¥11,006.2、今天该跟进 1 个 |
| `r178-b-drawer.png` | 抽屉上半：客户 + 商机字段，阶段「已报价」 |
| `r178-c-quote.png` | 三项报价明细 + 已生成 QT-261227-001（¥11,006.2）+ 邮件主题正文预填、附件已勾 |
| `r178-d-timeline.png` | 时间线（create → quote×2 → mail_out → mail_in）与「这个客户的来信」4 封带附件 |
| `r178-e-newdeal.png` | 新建商机弹层，客户下拉已带「惠州精工五金 · 李工」 |
| `r178-f-mail-entry.png` | 邮件页右上「商机」入口 |
| `r178-g-mail-quote.png` | 报价信打开：QUOTATION 卡片正文 + xlsx 附件 6.2 KB |

## 7. 已知边界

- 客户邮箱与测试邮箱相同，所以历史自测信也被挂进了时间线（真实客户不会）。真实数据里只会挂该客户地址的来信。
- 同一商机重复生成报价沿用同一编号（覆盖文件），时间线会记一条新的 `quote` 事件，金额随之更新。
- 目前只有单账号发信；多账号（1688/阿里国际站邮箱）留到后续。
