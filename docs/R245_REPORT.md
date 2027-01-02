# R245：状态页搬进工作台，左侧菜单在全站补齐

一句话：你截图里那页浅色「状态」不是独立看板该有的样子 —— 它没有左侧菜单、也不在工作台里。现在**本体是工作台里的 `/hud/status.html`**（同一套深色外壳 + 左侧导航 + 底栏），老地址 `/status.html`、`/static/status.html` 一律 307 过去；顺手把 `pay.html`、`site.html` 这两页也补上了左侧菜单，并加了两条测试防止以后再漏。

## 你问的三件事，逐条对应

| 你的问题 | 结论 | 这一轮做了什么 |
| --- | --- | --- |
| 这个状态是不是还有很多功能没有完善 | 原来那页**功能不缺、外壳缺**：它读的是同一批真实接口（健康、后台任务、通道真假、在线、2FA、工单 SLA），但排在浅色独立页里、没有菜单，看着像另一个产品 | 重写成工作台里的一页：六个区块每块都加一句白话说明（这数字是什么、异常时意味着什么），加「刷新 / 自动刷新 15 s / 上次刷新时间」，原始 JSON 折进 `<details>` 里备查 |
| 左侧菜单要一致存在 | 之前只有 14 个页面被测到，后加的邮件、门牌号链、设置、收银台、主页屏全在覆盖之外，所以「有的页有菜单、有的没有」能一直活着 | 实测 `hud/` 下 **0 个页面缺菜单**；`pay.html`（收银台）、`site.html`（主页屏）补上 `<nav id="hudNav">` + `nav.js`；菜单「系统」组新增「运行状态」 |
| 不要出现弹出浏览器 | 工作台内的 `target="_blank"` / `window.open` 已被 `nav.js → win.js` 接管成浮窗；会真弹窗的只剩「没引 nav.js 的页面」 | 加测试：hud 下任何页面写了 `target="_blank"` 就必须引 `nav.js`，否则算回归失败 |

## 改了什么（精确到文件）

- `hud/status.html` **新建**：深色外壳、左侧导航、六张卡（服务本身 / 后台任务 / 外部通道 / 实时通道 / 二次验证 / 工单 SLA）+ 原始返回；自动刷新开关存在 localStorage，默认开。
- `app/main.py`：`/status.html`、`/static/status.html` 两条 307 → `/hud/status.html`（声明在 `/static` 静态挂载之前才抢得到）。
- `web/status.html` **删除**（旧浅色页），`web/app.html` 三处「状态」链接改指 `/hud/status.html`。
- `app/tickets_sla.py`：工单通知里的 `link` 由 `/status.html#ticket-N` 改成 `/hud/status.html#ticket-N`（4 处）。
- `hud/nav.js`：「系统」组新增 `status.html`「运行状态」，悬停说明写的是这页干什么。
- `hud/pay.html`、`hud/site.html`：补统一导航（此前是仅有的两个没挂菜单的 hud 页面）。
- `tests/test_hud_shell.py`：`PAGES` 从 14 页扩到 25 页；新增三条断言 —— 状态页在老地址上 307、`hud/` 下每页都必须有菜单、写了新窗口链接的页面必须引 nav.js。

## 取证

- `scripts/r245_status.py` 实测（8055）：
  - `/status.html` → **307** `Location: /hud/status.html`；`/static/status.html` → **307** 同址；真浏览器打开老地址后 `location.pathname === /hud/status.html`。
  - `/hud/status.html` → **200**；左侧导航宽 **208 px**、菜单文本含「运行状态」；健康徽标「正常」；后台任务「9 项注册 / 9 项运行中」；外部通道 **9 行**。
  - `hud_pages_without_nav = []`（全站 hud 页面都有菜单）。
- `docs/screenshots/r245-a-status.png`：新状态页实拍（左侧菜单 + 底栏 + 六张卡）。
- 测试：`tests/test_hud_shell.py` **40 passed**；回归 **184 passed / 2 failed**（仍是 `test_r52_group_chat::test_at_ai_runs_real_tool`、`test_r94_group_reply::test_at_all_with_open_question_speaks_once` 两条既有 AI 回复断言）。

## 还剩下的「不在工作台里」的页面（下一轮可继续收）

`web/` 下仍有 14 个 html，其中真正会被人点到的有 6 个：

- `app.html` —— R174 的旧浅色外壳，现在菜单里还挂着「工作台概览（旧版浅色外壳，只留作对照）」。**建议从菜单摘掉并 307 到 `/hud/home.html`**，留着只会让人以为工作台有两套皮肤。
- `admin.html`（后台管理）、`inbox.html`（收件箱）、`invoices.html`（发票）—— 都是浅色独立页，没有菜单；要么收进 hud，要么并到已有页面里。
- `login.html` / `reset.html` / `offline.html` —— 登录、重置密码、离线提示，属于「公众路径」，不进菜单是合理的，但主题应与工作台统一（现在是浅色）。
- 其余 6 个（`compliance/dashboard/licensing/rules/universe/world_runner`）已是跳 `app.html` 的过渡 stub。

要我把上面这批也一并收掉，说一声即可（默认先做「工作台概览」摘除 + 三个后台页收壳）。
