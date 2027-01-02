# R248 · 设置页补齐 + 邮箱驱动对话

> 用户这一轮的原话：**「完善设置里边的所有功能，这个 ai 工作台是通过邮箱驱动的，也就是交流都是通过邮箱完成的，也就是里边的对话也都是通过邮箱进行的」**
>
> 所以这轮是两件事，且第二件是第一件的理由：
> **① 设置页那些「只看状态」的卡片补成真能用的；② 让工作台的对话本身就是「往来邮件」。**

---

## 一、一句话结论

**邮箱现在是工作台的对话载体，不是旁边挂着的另一个功能。**
别人给你发信 → 自动归成一条「对话」→ 该 AI 接手的，AI 写好正文、**从你的邮箱真发出去**（并落「已发送」）→ 对方收到的是一封普通邮件；你也可以在同一个界面里自己打字回，同样走邮件。
设置页的「邮件账号」从一行统计变成**能增删检测收信的账号管理**，「外观」多了**打开工作台先到哪一页**，并新增**「邮箱驱动对话」**一整张卡。

---

## 二、设置页改了什么（10 张卡逐张交代）

| 卡 | R247 及以前 | R248 |
|---|---|---|
| 工作台主页 | 四种来源 + 地址 + 探测 + 保存 + 恢复默认 | 不变（本来就完整） |
| **外观** | 只有「纯图标栏」「收起更多入口」两个按钮 | **新增「打开工作台先到」**：我的世界（3D）/ 首页卡片 / 邮箱对话。存服务端（`settings.ui.prefs`），换浏览器进来还是同一落点；`GET/POST /api/ui/prefs`，`/` 的 307 跳转按它走 |
| **邮件账号** | 一行文字统计 + 一个「打开邮件」按钮，**加不了账号** | **真正的账号管理**：账号行（显示名/地址/连接状态/上次收信）+ **检测**（IMAP/POP3/SMTP 各报一次）+ **立即收信** + **删除**；折叠的「＋ 添加一个邮箱账号」表单（服务商下拉取自 `/api/mail/config.providers`、邮箱、显示名、授权码），加完**自动测一次**并回显结果 |
| **邮箱驱动对话（新卡）** | 不存在 | 总开关 / 三种「哪些信让 AI 回」/ 主题标记 / 白名单 / 检查间隔 / 每对话最多回几轮 / 回信末尾那句说明 / 保存 / **立即处理一次** |
| 自我升级 | 提案列表 + 回滚 | 不变 |
| 代码补丁 | 补丁列表 + 验证/应用/回滚 | 不变 |
| 模型分层 | 拆解层 + 执行层下拉 | 不变 |
| 长记忆 | 检索 / 回填 / 清空 | 不变 |
| AI 引擎 | 权重状态 + 预热 | 不变 |
| 服务 | 只读 origin/port/path | 不变（诊断导出留到下轮，见「诚实的边界」） |
| 版本与升级 | 版本 / 检查 / 快进合并升级 | 不变 |

顺手修掉的**真 bug**：设置页里 `<input>` 没写 `type` 的一律是 `input[type=text]` 选不中的（CSS 属性选择器要求属性存在），所以这些输入框吃不到 `side.css` 的 `width:100%` —— 表现为**输入框右边被父容器裁掉一截**（截图里 白名单 那个框的右边缘就是硬切的）。已给 `maEmail/maLabel/dvTag/dvAllow/dvSig/mtUrl/mtModel/lmQ` 全部补上 `type="text"`，并重截图确认不再裁切。

---

## 三、邮箱驱动对话：怎么跑

### 数据模型（迁移 `120_mail_driver.sql`）

| 表 | 作用 |
|---|---|
| `mail_convs` | 一条对话 = 一个话题 + 一个对方。字段：`account_id / peer_addr / peer_name / subject / thread_key / ai_session_id / ai_enabled / status / turns / last_in_at / last_out_at / last_msg_id`，`UNIQUE(account_id, thread_key)` |
| `mail_conv_msgs` | 对话里的每一封 → `mail_msgs.id`，记 `direction`(in/out) 与 `by_ai`。`UNIQUE(conv_id, msg_id)` |

**为什么正文不在新表里**：正文的唯一权威必须是那封邮件本身（能导出 eml、能转发、能给第三方看、能上链存证）。`ai_session_id` 只是旁挂，删掉 AI 会话也不丢对话。

`thread_key` 的归一：去掉 `[WB]` 标记 → 剥掉开头的 `Re:/Fw:/Fwd:/回复:/转发:`（可多层）→ 压空白 → 转小写。所以「报价 [WB]」和「Re: 报价 [WB]」归成同一条对话（有测试钉住）。

### 引擎 `app/mail_driver.py`

- `cfg()/save_cfg()`：配置存 `settings["mail.driver"]`，默认 `{enabled:false, allow_mode:"tag", subject_tag:"[WB]", allow_list:[], auto_reply:true, reply_quoted:true, interval_sec:120, max_turns:6, signature:"…"}`。
- `should_drive(peer, subject, cfg)`：**默认 `tag` 模式**，只回主题带 `[WB]` 的信；`whitelist` 模式**白名单为空就谁都不回**（空列表=全放开是经典事故，这里反着来）；`all` 模式存在但刻意标了「不推荐」。
- `ingest()`：把还没归会话的 `mail_msgs` 归进 `mail_convs`，**幂等**（重跑 `ingested=0`，不会新建重复会话）。
- `reply(conv_id, text, by_ai)`：**真 SMTP 发送**（复用 `mail_api._smtp_send`），`In-Reply-To` 取自最新来信的 Message-ID，正文按 `reply_quoted` 追加「原始邮件」引用块；发完写一条 `folder='sent'` 的 `mail_msgs` 并挂进对话。**发信失败也照样落痕**（`ok:false` + 错误串），否则用户以为发了、实际什么都没发生。
- `ai_reply(conv_id)`：把最近 6 封往来（我方/对方分别标注）拼成上下文，调 `ai_copilot.respond(ai_session_id, prompt)` 生成正文 → 追加签名 → 走 `reply(by_ai=True)`。**同一对话 `turns` 到 `max_turns` 就拒绝**（防两个机器人互回停不下来）。
- `run_once()`：归集 → 只挑「**最后一封是来信**」且 `ai_enabled` 且 `should_drive` 的会话 → 逐条 `ai_reply`（默认一轮最多 5 封）。最后一封是我们发的就跳过——不自说自话。
- `sweep()`：后台任务入口，按 `interval_sec` 自己节流（记 `mail.driver.last_run`），所以任务每 60 s 醒一次也不会真去收信。

### 接口 `app/mail_driver_api.py`

`GET|POST /api/mail/driver`、`GET /api/mail/conv/list`、`POST /api/mail/conv/ingest`、`POST /api/mail/conv/run`、`GET /api/mail/conv/{id}`、`POST /api/mail/conv/{id}/reply`、`POST /api/mail/conv/{id}/ai`、`POST /api/mail/conv/{id}/toggle`。

> 路由顺序有讲究：`/conv/list|ingest|run` 这些**静态段必须写在 `/conv/{conv_id}` 之前**，否则 FastAPI 先按 `{conv_id}: int` 去解析 "list"，直接 422。有测试 `test_api_static_paths_not_parsed_as_conv_id` 钉住。

### 页面 `hud/mailchat.html`（新，约 16 KB）

左：会话列表（标题去 `Re:`、对方地址、封数、AI 回了几轮、**AI 会接 / 仅收不发** 两个标记、最后一条摘要、搜索框、归集新信）；
右：线程气泡（我方靠右、AI 写的单独标「AI 写的」）+ 底部输入框（发送即发邮件）+ **让 AI 回一封** + 该对话的 AI 开关。
页首一段白话说明「这里的每一条对话就是一封真邮件」。
`hud/nav.js` 新增分组**「沟通」= 邮箱对话 / 群聊**（群聊从「世界」组挪过来，因为它本来就是沟通；其余组不动）。

### 后台任务

`app/tasks_boot.py` 的 `TASKS` 新增 `("mail_driver_sweep", "app.mail_driver:sweep", 90)`，`/api/health` 的 `tasks_running` 从 8 变 **9**（实测确认）。

---

## 四、验收（都是跑出来的，不是说的）

| 项 | 结果 |
|---|---|
| 新测试 `tests/test_r248_mail_driver.py` | **23 passed**（归集/幂等/线程归并/三种触发模式/真发信参数/引用原文/轮数上限/人工回不计 AI 轮/发不出去也留痕/批量只回"最后一封是来信"/API 全链路/落点偏好/页面与导航存在） |
| `tests/test_hud_shell.py` | PAGES 加 `mailchat`，**41 passed** |
| 全量 `pytest tests -q` | **929 passed / 38 failed**（38 条与 R247 的 905/38 是同一批环境依赖既有失败，一条没新增） |
| 接口自检 `scripts/r248_audit.py`（8061 实机） | **11/11 通过**（含 `/` 按落点 307 到 `mailchat.html`） |
| 实机截图 | `docs/screenshots/r248-a-settings.png`（设置页全貌：邮件账号卡 + 新增落点下拉）、`r248-c-mailchat.png`（三条对话：私人=不自动回/仅收不发；排产与报价=AI 会接）、`r248-e-driver.png`（驱动卡全字段） |

**这张表里「真发信」的边界**：SMTP 调用参数（收件人、`Re:` 主题、`In-Reply-To`、引用原文、落「已发送」）全部在测试里用**假 SMTP**验过；AI 回复用**假 respond**验过。也就是说「链路接得对」有证据，**「真跨公网发出去」这轮没测**——这需要你自己的真实邮箱授权码，我不替你发。

---

## 五、诚实的边界（下一轮可继续）

1. **没接过真邮件服务器**：这轮没有你的授权码，所以 IMAP/SMTP 只验到「参数与落痕正确」。你在设置页填上真实授权码、点「检测」，一次就能知道通不通。
2. **AI 回信质量取决于本机权重**：`ai_copilot.respond` 走的是现有链路（规则先跑、认不出才问本机小模型）。邮件里问的东西超出规则覆盖范围时，回信会偏笼统——不是这轮的 bug，是模型能力边界。
3. **没做「多账号分流」**：`mail_convs.account_id` 记了，但驱动默认只认第一个账号（与 `mail_api._acct(None)` 一致）。多邮箱要按账号分流，得再给 `_acct` 加选择逻辑。
4. **附件不进 AI 上下文**：只读正文，附件名有标记但不解析。
5. **设置页「服务」卡还是只读**：诊断导出（打包 err.log + 表结构 + 版本）排到下一轮。
6. **`web/` 浅色独立页收壳**仍未做（自 R246 排队）。
7. 仍等用户拍板两项：① 汇率是否接真实源；② `tickets/ticket_replies/ticket_events/oncall_roster` 四张死表能否 DROP。
