# R194 报告 —— AI 能按你的话升级自己（要你确认）· 豆包式输入框 · 工作台版本升级 · 设置页补完

本轮四件事，全部落地并实测：

| # | 你要的 | 落成什么 | 怎么验 |
|---|---|---|---|
| ① | AI 能自我迭代：通过对话让它升级自己，**升级要确认** | 「一句话 → 提案卡 → 你点确认 → 才生效 → 随时回滚」的完整闭环，四种改动：改说法路由 / 改说话方式 / 改技能默认参数 / 记待办 | `scripts/r194_be.py` 22 项全 PASS；副驾里实说一句，出提案卡（`r194-b`）→ 确认变「已生效」（`r194-c`）→ 点回滚回到上一版 |
| ② | 输入框功能与豆包一致 | 「+」聚合菜单（上传图片 / 任意文件 / 四句话模板）、🎤 语音输入、深度思考开关、发送键「有字才亮」、拖拽 + 粘贴图片即上传、生成中发送键变停止 | `scripts/r194_ui.py` 11 项全 OK；`r194-a-plus` |
| ③ | 工作台要实现升级功能 | 设置页「版本与升级」：当前版本 / 提交时间 / 这版做了什么 / 未提交改动数 / 检查更新 / 应用更新（`--ff-only`，需确认，脏工作区拒绝） | `GET /api/wb/version`、`GET /api/wb/check`、`POST /api/wb/upgrade`；`r194-e` 实测「已是最新（本地 d2871b9，远端 d2871b9）」 |
| ④ | 完善设置页面 | 新增「自我升级」卡（当前说话方式 / 默认参数 / 全部提案历史 + 一键回滚）与「版本与升级」卡；右栏不再空 | `scripts/r194_ui2.py` 7 项全 OK；`r194-d`、`r194-e` |

---

## ① 自我升级：为什么是「提案 + 确认」而不是「AI 自己改代码」

你原话是「它也可以按照我的指令升级，这个事需要确认的」。所以这轮只做**能被验证的改动**，
不做「AI 自己生成补丁改自己」——那需要一套补丁闸门（编译、测试、回滚），现在没有，
放开就等于让它在你不知情时改自己的行为。

四类能真实改变行为、也能一键退回的改动：

- **改说法路由**「以后我说找文件就是检索文件」→ 写进路由词表（新建一个 router 版本，
  note 标 `自升级 #N`），下一句「找文件」直接命中 `files.search`（实测召回 1.84 → 3.12）。
- **改说话方式**「说话再简短一点，别超过两句」→ 存 `settings.selfup.persona`，
  拼进每一轮的系统提示（实测 `system_prompt()` 尾巴出现「用户的额外要求：…」）。
- **改默认参数**「以后读文件默认 lines=200」→ 存 `settings.selfup.defaults`，
  调技能时你没给这个参数就自动补（实测 `file.read` 拿到 `lines=200`，且是 int 不是字符串）。
- **待办** 说「给自己加个导出功能」这种没有具体改动的 → 记一条 note，回话告诉你能立刻生效的是哪三种。

版本与回滚：`kw` 每次写入都新建 router 版本并记住上一版，回滚就是把 `active` 切回去；
`persona` 回滚是清空、`default` 回滚是删掉该技能的键。

关键落点：`apply(item_id, confirm=False)` 直接返回 `{"error":"need_confirm"}`，
**没有 confirm 一个字节都不改**（`r194_be.py` 的 `apply.need_confirm` + `apply.no_side_effect` 两项就是钉这个）。

### 解析上踩的三个坑（都已在代码里修掉）
1. `「以后我说出货就是导出报表」` 原来自检失败：内核召回对**短语**分不够（0.0），
   降级成待办。补了一层「技能描述中文二元组覆盖率」匹配（`_tool_by_label`，阈值 0.4），
   并把动词当权重——`读文件` 里「读」命中 `file.read` 的描述才不会被 `workspace.overview` 抢走。
2. `说话再简短一点` 漏了：正则要求「说话」后面紧跟 `更|别|少`，而口语是「说话**再**简短」。
   改成助词组可空 + 任意内容。
3. `我要给你升级：以后我说 X 就是 Y` 整句被当成一句笼统「升级」：加了引子剥离
   （`RE_UP_REFIX` 循环最多 3 次），剥完再解析；解析不出且确实是升级语气时，仍回一条带三种示例的待办。

## ② 输入框：和豆包对齐到什么程度

| 豆包有 | 这里 | 备注 |
|---|---|---|
| 左侧「+」聚合菜单 | ✅ | 上传图片 / 任意文件 / 「读这个文件」「总结要点」「抽出表格」「我要给你升级」四句话模板（点一下填进输入框，不直接发送） |
| 拖拽 / 粘贴图片 | ✅ | 拖到输入框会高亮；粘贴板里的文件直接上传 |
| 语音输入 | ✅（不可用时明说） | 用浏览器 `webkitSpeechRecognition`；Chrome/Edge 有，Firefox 没有 → 点一下会告诉你「这个浏览器没有语音识别」，不做静默无反应的按钮 |
| 深度思考开关 | ✅（原有） | 走本机权重 |
| 发送 / 停止合一 | ✅ | 有字时发送键变蓝，生成中变成红色停止键 |
| 联网开关 | ❌ 没做 | 本机没有联网检索后端，做一个假开关比没有更糟。要做的话是独立一轮（接搜索源 + 引用） |

## ③ 版本与升级：安全边界

- **查更新**只 `git fetch`，不动工作区；连不上 GitHub 时如实报「查不了 + 原因」（本轮实测过一次 21 s 超时的连接失败）。
- **应用更新**要 `confirm: true`，且**工作区有未提交改动就直接拒绝**（`dirty_workspace`）——
  那是你自己的活，不能被一次 pull 冲掉。
- 只用 `--ff-only`：不能快进就停下说明，绝不自动 merge/rebase/stash。
- 升级后**不自动重启服务**，只提示「重启 8013 后新代码生效」——重启会打断正在跑的东西，交给你决定。

## ④ 设置页

左栏：工作台主页 / 外观 / 邮件账号 / **自我升级**（说话方式、默认参数、提案历史 + 回滚）；
右栏：AI 引擎 / 服务 / **版本与升级**（版本、时间、这版做了什么、未提交改动、检查更新、应用更新）。
两张卡都沿用既有蓝黑主色与 `Noto Sans SC`，没有引入新主题。

---

## 实测表

```
python scripts/r194_be.py
PASS migration.105 | 表 self_upgrade 12 列齐全
PASS parse.kw        | 「找文件」→ files.search
PASS parse.persona   | 调整说话方式
PASS parse.default   | file.read 默认 lines=200
PASS parse.none      | 天气那句不会被当升级指令
PASS apply.need_confirm / apply.no_side_effect  | 不确认 → 词表一个字节没变
PASS apply.ok / kw_effective / recalled | 确认后新版本 + 「找文件」召回 3.12
PASS rollback.ok / rollback.restored    | 回滚后词表与原来逐字节相同
PASS persona.applied / persona.in_prompt | 人格进了系统提示
PASS default.args    | lines == 200（int）
PASS wb.version      | d2871b9
RESULT R194-BE-OK
```

```
python scripts/r194_ui.py            → RESULT R194-UI-OK（11 项）
python scripts/r194_ui2.py           → RESULT R194-UI2-OK（7 项，含"页面无 JS 报错"）
```

服务：重启后 `GET /api/ai/selfup/summary` 200、`GET /api/wb/version` 200。

## 踩坑与已修

- **`default_args` 运算符优先级**：`return m.get(tool) or {} if isinstance(m, dict) else {}`
  在 m 不是 dict 时会先算 `{} if ... else {}`，把 `m.get` 的结果丢掉。改成显式分支。
- **`$('attach')` 被我删掉但 JS 还在绑**：会让整段初始化脚本抛错（后续所有按钮失效）。
  改成「+」菜单 + 隐藏 `#file`，并把发送键高亮 `paintSend()` 挂到 input / 附件变化上。
- **PowerShell 里批量替换 CSS 用 `-replace` 会吃到正则**：改成读全文 `.Replace()` 再 `WriteAllText`，保留 UTF-8 无 BOM。
- **最需要记下来的一条**：清理测试数据的脚本用 `LIKE '%关键词%'` 删会话，误伤了 2026-12-21 的
  一条旧自检会话（标题「这份附件讲的是什么」，内容是 R38 附件测试）。原因是 Playwright 复用了
  localStorage 里的会话 id，测试消息直接进了旧会话。两个修正已落地：
  ①UI 自检先点「新对话」再发，并回读 `wb_ai_sid` 只删这一条；
  ②清理一律按显式 id 列表，不再按内容模糊匹配。被删会话的正文在 WAL 里仍有残留可读，
  内容是 R38/R39 的自检（`r38-brief.md`、`r39-quote.pdf`、「这栋楼一共几层几间」），不是业务数据。

## 还没做

- 「AI 自己写代码改自己」的补丁闸门（编译 + 测试 + 自动回滚），需要单独一轮。
- 输入框的联网开关（缺后端检索源）。
- 自升级目前只覆盖四类动作；要加「改某个技能的默认模型」「改召回阈值」也是这个模式的延伸，
  但阈值改动会全局影响命中率，得配评测集才敢放。

## 文件

新增：`app/migrations/105_self_upgrade.sql`、`app/self_upgrade.py`、`app/self_upgrade_api.py`、
`app/wb_upgrade.py`、`app/wb_upgrade_api.py`、`scripts/r194_be.py|r194_ui.py|r194_ui2.py|r194_clean.py`、
`docs/screenshots/r194-a-plus.png|r194-b-proposal.png|r194-c-applied.png|r194-d-settings.png|r194-e-version.png`
改：`app/ai_copilot.py`（升级拦截 / `system_prompt()` 人格注入 / `run_one` 默认参数兜底）、
`hud/copilot.html`（提案卡 + 豆包式输入框）、`hud/settings.html`、`hud/settings.js`
