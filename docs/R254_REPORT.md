# R254 — 汇率接真实源；「工作台概览 / 浅色独立页」核对为已完成

用户这轮交了两件：① web/ 下浅色独立页收进工作台外壳（app.html 的「工作台概览」还挂菜单）；
② 汇率要真实源，不要演示值。第二件是真活，第一件在 R251 就做完了，本轮只做核对。

## 一、汇率：现在是真实报价，不是手填演示值

### 新增 `app/fx_source.py`

- 两个免费、无需 Key 的提供方按顺序试：`open.er-api.com/v6/latest/CNY`（主）、
  `latest.currency-api.pages.dev/v1/currencies/cny.json`（备）。前者拿不到（超时/格式变）自动换后者。
- 只取财务在用的 13 个币种（CNY 之外的全部 `tax_rules.CURRENCIES`），不把整张 170 币种表灌库。
- **`as_of` 用提供方公布的报价日**，不是「我什么时候拉的」。记账规则不变：按业务日取「不晚于当日最近一条」。
- 落库方向与既有数据一致：`base=外币, quote=CNY, rate=1 单位外币折多少 CNY`。
- `source` 三类可辨：`live:<提供方>` / `manual` / `seed:<日期>`。
- **手工改过的行不会被自动刷新覆盖**：`ON CONFLICT ... DO UPDATE ... WHERE source LIKE 'live:%' OR source LIKE 'seed:%'`。
  财务手工校正永远优先，机器只补缺。
- 缓存写在 `settings['fin.fx.live']`，TTL 6 小时（报价方本来就按日更新）；拉失败后 30 分钟内不再重试，
  避免每开一次页面都卡在外网超时上。
- **拉不到就明确失败**，把错误原文留在缓存里给界面展示，绝不悄悄退回演示值。

### 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/api/finance/fx/live` | 汇率源状态；过期就在**后台线程**拉一次（不阻塞首屏） |
| POST | `/api/finance/fx/refresh` | 强制拉真实汇率并落库（`finance:settle` 权限） |

服务启动时（`lifespan`）也顺手检查一次，缓存过期就后台拉 —— 这样报表不用等「有人打开财务页」才有真实汇率。

### 界面（`hud/finance.html` 汇率卡）

- 顶部新增状态条：`汇率源：open.er-api.com · 真实报价` + 「立即拉取真实汇率」按钮 + 一行口径说明
  （报价日、最近拉取时间与几小时前、TTL、真实源币种数、还缺哪些、仍有演示值时红字点名）。
- 汇率表「来源」列改成徽标：绿色「真实 open.er-api.com」、红色「演示值（日期 手填）」、黄色「手工校正」。
- 拉取失败时：黄/红状态条 + 错误原文 + 「不会悄悄换成演示值」的说明。

### 用户库实测（8010）

- 首次调用触发后台拉取，已写入 **13 条**真实汇率，`as_of=2027-01-02`，`source=live:open.er-api.com`，
  `seeded=[]`、`missing=[]`。
- 抽查：USD/CNY **6.67944667**、JPY/CNY **0.04104404**、AED/CNY **1.81878698**、KWD/CNY **21.2350293**
  —— 与提供方当日报价一致（此前库里是手填 7.18 / 0.0478 / 1.955 的演示值）。
- 之前从没录过的 BHD / CAD / KRW / KWD 这次也补齐了（原来「汇率缺项」是这四张）。

### 测试

`tests/test_r254_fx_live.py`（7 passed）：真实源方向换算、**手工行不被覆盖**、演示值能被标红、
主源失败自动切备源、全失败时 `ok:false` 且带错误原文、接口字段齐全、前端必须出现状态条与「演示值」徽标。
连同财务/发票/税务族一起跑：`-k "finance or fx or invoice or tax"` → **41 passed**。

## 二、「工作台概览 + 四个浅色独立页」：R251 已完成，本轮复核

- `web/` 目录现在只有 `login.html / reset.html / offline.html`（公众路径，已统一蓝黑）+ `config.js / sw.js / theme.css / manifest.webmanifest`。
  `app.html`（旧外壳）、`admin.html`、`inbox.html`、`invoices.html` **文件已删**。
- 老地址统一 307：
  `/static/app.html`、`/app.html` → `/hud/home.html`；`/static/admin.html` → `/hud/admin.html`；
  `/static/inbox.html` → `/hud/inbox.html`；`/static/invoices.html` → `/hud/finance.html`。
- `hud/nav.js` 里没有「工作台概览」这一项；`admin.html` / `inbox.html` 出现在菜单里是 **hud/ 下的工作台版**
  （「审批与举报」「网页收藏」），不是当年的浅色独立页。

结论：这项不需要返工。若是你在旧标签页/缓存里还看到「工作台概览」，那是浏览器缓存了 R251 之前的
`app.html`，硬刷新一次即可。

## 三、遗留（与上轮一致，未变）

- **C 盘只剩约 370 MB**，工作台库（333 MB）在 C 上。建议把 `C:\Users\Administrator\.ai-workbench`
  整体迁到 D 盘（例如 `D:\ai-workbench-data` + `WORKBENCH_WORKSPACE`），要迁我下轮做。
- 用户库「合规清单」有一条真实缺口：**中国蓝票 7 张里有 3 张缺买方税号**（`cn_buyer_tax_id`）。
  这是历史发票数据问题，补录买方税号即可，不属于代码缺陷。
- `hud/index.html`（驾驶舱 2D）/`micro.html`/`entity.html` 仍是「撤下但保留」，删不删仍待你点头。
