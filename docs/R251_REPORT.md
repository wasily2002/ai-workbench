# R251 · 浅色独立页收壳 + 商机整删除 + 本机信任开关 + 浮窗让 GPU

> 一句话：工作台之外不再有"能点进去的浅色页"，商机整套删掉，本机信任做成设置里的开关，
> 浮窗里跑 3D 时宿主页让出 GPU。

## 一、这轮的四件事（都是上一轮末尾列出来待办的）

### 1. 收壳：浅色独立页全部搬进工作台

原来 `web/` 下有 14 个 html：1 个旧外壳（`app.html`，73 KB）、3 个真功能后台页（`admin` 审批举报 / `inbox` 收集箱 / `invoices` 发票）、
6 个"跳 app.html"的过渡 stub、以及 `login/reset/offline` 三个公众页。用户反复说的是
「**工作台页面左侧菜单要保持存在，好多页面都不显示左侧菜单**」「**都要在这个工作台中展示内容不要弹出浏览器**」，
所以这轮把它们一次收干净。

| 旧地址 | 处理 |
| --- | --- |
| `/static/app.html`、`/app.html` | 文件删除；307 → `/hud/home.html`；菜单里的「工作台概览」摘掉 |
| `/static/admin.html`、`/admin.html` | **改成工作台里的新页** `hud/admin.html`（审批与举报，带左侧菜单）；旧地址 307 过去 |
| `/static/inbox.html`、`/inbox.html` | 307 → `/hud/inbox.html`（网页收藏，本来就有工作台版） |
| `/static/invoices.html`、`/invoices.html` | 307 → `/hud/finance.html`（财务页里本来就有发票与红冲） |
| `index / dashboard / compliance / licensing / rules / universe / world_runner` | 6+1 个过渡 stub 文件删除；按表 307 到各自真正的落点 |
| `login.html / reset.html / offline.html` | 文件保留（公众路径，可能被直接打开），**追加暗色覆盖**统一到蓝黑 + Noto Sans SC |

跳转表写在 `app/main.py` 的 `_LEGACY`，两条路由都查它：`/static/{page}.html` 与 `/{page}.html`。
表里没有的页面仍然 404（不制造"什么都跳首页"的假象）。

新增 `hud/admin.html`：两栏卡片，审批（pending 才给「通过/驳回」）+ 举报（open 才给「已处理」），
调既有 `/api/admin/approvals`、`/api/admin/reports`，顶上一句白话说明"这页是什么、原来在哪"。
菜单「系统」组第四项：`审批与举报 · 高风险操作的审批单、举报工单；本机操作者在这里拍板`。

### 2. 商机（CRM）整套删除

上一轮留下的问题是：`app/crm_api.py` 还在仓库里、`hud/crm.html` 是"撤下 + 说明条"状态，菜单进不去。
判断依据是用户原话「**商机不要了**」——留着就是死代码，而且这条线（询盘 → 加工/外贸报价单 xlsx → 跟进）
本来就是 CNC 报价业务，属于致远时代官网报价系统那一侧，工作台里不该有第二份。

删了：`app/crm_api.py`（路由随 `*_api` 自动装载，删文件即不挂）、`hud/crm.html`、`hud/crm.js`、
`hud/js/retired.js` 里的 crm 条目。老链接 `/hud/crm.html` 307 → `/hud/mail.html`（询盘往来本来就在邮件里）。
`/api/crm/*` 现在 404，有测试钉住。

### 3. 本机信任做成设置里的开关

以前只有环境变量 `WB_LOCAL_TRUST`，改一次要关服务、改启动参数、再起来 —— 用户看不出这个开关存在。

- `app/local_trust.py`：`trust_enabled()` 改成 **设置页（settings 表 `local_trust.enabled`）> 环境变量 > 默认开**。
  没在界面上动过时，`WB_LOCAL_TRUST=0` 照样能关（环境变量仍是最后兜底）。
- 新 `app/local_trust_api.py`：`GET /api/local-trust` 回 `{enabled, source: setting|env|default, scope}`，
  `POST /api/local-trust {enabled}` 落库立即生效，非法值回 `{ok:false}`。
- `hud/settings.html` 新增卡片「本机信任（免登录）」，`hud/settings.js` 接 `ltLoad/ltToggle`。
  卡片上写清口径：**只影响回环地址（127.0.0.1 / ::1）的无会话请求；局域网与公网一律要登录**——
  不写这一句，用户会以为这开关是"给外人开门"。

### 4. 浮窗里跑 3D 时，宿主页让出 GPU

症状：世界页里开一个 3D 浮窗（门牌号链/对话建模/室内），两个 WebGL 上下文同时渲染，老机器掉到约 5fps。

- `hud/nav.js`：加统一暂停闸门 `window.__hudPaused()`，听 `hud-pause` 事件。
- `hud/win.js`：400 ms 轻轮询判断"有没有非最小化的 3D 页浮窗"（`universe3d|world3d|chain3d|model3d|indoor|planet`），
  状态变化时才 `dispatchEvent(new CustomEvent('hud-pause', {detail:{on}}))`，不制造噪声。
- `hud/universe3d.html`：主渲染循环 `frame()` 开头读闸门，为真就只排下一帧、什么都不算（并重置 `last`，
  恢复后不会因为"暂停了很久"来一次瞬移）。

实测（`scripts/r251_shot.py` 顺手做的）：`hudPaused` before=0 → during=1 → after=0。

## 二、取证

- `scripts/r251_check.py`：**33 passed / 0 failed**（15 条旧地址跳转、商机页面 307 + 接口 404、8 个新页/公众页 200、审批举报接口可读、本机信任开关读/写/生效/非法值）。
- `tests/test_r251_shell.py`：**20 passed**。
- `tests/test_hud_shell.py` + `tests/test_r246_no_ticket_feature.py`：**45 passed**（两个旧测试跟着改了口径：
  导航里必须有 `admin.html`、不能有 `/static/app.html`；扫"工单"残留的对象从已删的 `web/app.html` 换成现存页）。
- `scripts/r251_shot.py`：四张截图 + 暂停闸门实测。

## 三、这轮自己拍的板（用户让"自主决定"）

1. **撤下的页直接删文件 + 307**，不留长期说明条 —— 说明条本身就是"能点进去的旧页"，与"一切在工作台内"冲突。
2. **`admin/inbox/invoices` 不是"删功能"而是"搬功能"**：审批举报新做工作台页；收集箱、发票本来在工作台里就有，直接指过去。
3. **商机删后端**，理由见上（用户已否决 + 属 CNC 报价线且已在官网那侧）。
4. **本机信任开关默认开、说明只作用回环**，环境变量保留为兜底。
5. **浮窗不暂停就一直不吃主动作**：只有在"浮窗里确实是 3D 页且没最小化"时才暂停宿主，普通 HTML 浮窗不触发。

## 四、没做 / 待办

- `web/` 现在只剩 `login/reset/offline` 三个页 + `config.js/theme.css/sw.js/manifest.webmanifest/icons/engine/vendor`，
  这些都还有用（PWA 外壳、主题、引擎）。`theme.css` 里可能还有旧浅色变量，下一轮可顺手清。
- `hud/index.html`（驾驶舱 2D）、`hud/micro.html`、`hud/entity.html` 仍是"撤下但保留"状态；要不要也删，等用户一句。
- 本机信任关掉后，工作台内部那些"打开即读"的页面会开始要登录 —— 这条路径没做完整的回归取证（本轮只验了接口层）。
- 仍等用户拍板：汇率是否接真实汇率源；`tickets/ticket_replies/ticket_events/oncall_roster` 四张死表能否 DROP。
