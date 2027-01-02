# R263 报告：清备份 + 剩下四件收口

用户一句话批下来：「`D:\wb-backup` 那 1.5 GB 备份要不要清。删除。同时完成剩下的四件」。

## 一、备份清掉了

`D:\wb-backup`（r252 / r253 / r257-oldC 三个目录，实测 **1.18 GB**，不是 1.5 GB——顺手更正）已整目录删除。
删除前 D 盘剩 9.96 GB，删完 **11.14 GB**。C 盘那 0.43 GB 的紧张局面与这批备份无关（备份本来就在 D）。

> 说明：这轮没有任何 schema 变更（只删页面、加解析器、改文案），所以不需要再留库快照。
> 以后要动库结构，仍按老规矩「先备份库 → 再迁移」。

## 二、`.xls`（Excel 97-2003）能直接看了

- venv 装 `xlrd 2.0.2`，并写进 `requirements.txt`：`xlrd>=2.0.1   # R263：邮箱附件里的 .xls（97-2003 老格式）也要能直接看，靠它读格`。
- `app/mail_att_view.py` 新增 `_xls_sheet()`：逐工作表取格，日期格按 `xldate_as_datetime` 转成人能读的
  `YYYY-MM-DD`（整点 00:00:00 直接省掉），空行/尾部空列照 R261 的规则裁掉，行数/列数/单元格长度仍受
  `MAX_ROWS/MAX_COLS/MAX_CELL` 约束；`view()` 里 `.xls` 走它，原来那句「没装 xlrd，另存为 xlsx」的
  `old_excel` 分支**删掉**（留着会让人以为还用不了）。
- 前端 `hud/mail.js` 的 `PREVIEWABLE` 补上 `.xls`，这样附件行会出现「直接看」按钮，而不是只给下载。
- 测试样本 `tests/fixtures/xls_sample.xls`（5.5 KB，两张表：工序卡 / 合计）由
  `scripts/make_r263_xls_fixture.py` 生成（生成要 `xlwt`，**跑测试只要 xlrd**）。
- 新增 `tests/test_r263_xls_att.py`（3 passed）：真 .xls 拆成两张表且表头正确、数字格 `6.5` 不丢、
  坏文件给 `parse_failed` 而不是把二进制当文本、`old_excel` 提示不许回来。

实测（截图 `r263-a-xls.png`）：打开 `工序卡.xls` → 预览框出现「工序卡 / 合计」两个工作表标签、
表头「工序 / 设备 / 工时(min) / 刀具」、4 行数据，`pBody` 里没有任何 JSON。

## 三、驾驶舱 / 微观 / 意识体三页：真删

- 删文件：`hud/index.html`、`hud/micro.html`、`hud/entity.html`。
- `app/main.py`（**必须写在 `/hud` 静态挂载之前**）补四条兜底，老书签不撞 404：

| 老地址 | 307 落到 |
|---|---|
| `/hud/index.html` | `/hud/home.html` |
| `/hud/micro.html` | `/hud/home.html` |
| `/hud/entity.html` | `/hud/chain3d.html` |
| `/hud`、`/hud/` | `/hud/home.html`（以前靠 static 的 `html=True` 兜到 index.html，那文件删了目录地址会 404） |

- **连带清掉指向它们的入口**（只删页面不删链接，等于给用户留一个点进去就跳走的按钮）：
  - `hud/home.html`：撤掉「驾驶舱」按钮（进世界入口仍在，`进入 3D 世界` + `图书馆` 两个都保留）。
  - `hud/indoor.html`：撤掉每间房上的「工位 → 去微观抓取」小按钮（连同 `.room .bench` 的三处 CSS
    与 `openBench()` 函数），房间只剩「走进去看」。
  - `app/ai_copilot.py` 的 `bench.pin` 技能：文案从「钉一张工位、给出抓取的深链」改成
    「记下一张工位，只登记不跳页」，返回里不再拼 `/hud/micro.html?bench=` 深链（卡片也去掉「链接」一行）。
  - `hud/js/retired.js`：说明条收缩到只剩 `universe.html`（星图仍在，只是不进菜单），
    三页已删的不再需要「这页是什么」；同时去掉「按 index 认 `/hud/`」那段（目录地址现在走 307）。
  - 旧取证脚本：删 `scripts/r221_ui.py`（它的点击路径就在驾驶舱页里），
    `scripts/r241_probe_3d_entry.py` 里把「index.html 世界入口」那条换成首页的图书馆卡片。
- **引擎不删**：`app/micro.py`（六轴正逆解、抓放规划）与 `app/entity.py`（DID 身份登记）仍被世界里
  的物件摆放/身份流程调用，删的只是「单占一页」这件事；`/api/micro/*`、`/api/entity/*` 也还在。

## 四、备案号：这一步只能你做，我把它讲清楚了

`/api/chain/compliance` 仍是 **8/9**，唯一红项就是 `filing_no` / `filing_date` 空。

这个号**不能替你编**：它是属地网信办核发的编号，随便填一串会写进链、也过不了监管对账，等于给自己的
合规账本造假。所以本轮做的不是"填"，而是把「怎么拿到」写在那一项下面（`hud/js/chain3d.js` 合规面板）：

> ① 在「区块链信息服务备案管理系统」用主体信息注册账号；
> ② 提交本服务信息（服务名称 / 运营主体 / 节点类型 / 服务地域 / 数据留存天数，均从库里的备案行自动带出）；
> ③ 审核通过后拿到形如「京网信备 110108xxxxxxxxxxxxx 号」的编号，粘进输入框 →「保存并写链」。

拿到号填进去，那一项立刻转绿，并且这次变更会作为一笔 `compliance_filing` 交易上链（截图
`r263-d-compliance-hint.png` 可以看到三步说明与自动带出的主体信息）。

## 五、测试与取证

- 新增：`tests/test_r263_xls_att.py`（3 passed）。
- 改写：`tests/test_hud_shell.py`
  - `PAGES` 去掉 index / micro，`RETIRED` 只留 `universe`；
  - 新增 `test_retired_pages_are_really_gone`：三页文件必须不存在、老地址必须 307 到指定页、
    `/hud/` 目录地址也必须跳、`app/micro.py`/`app/entity.py` 仍在、
    并且**扫遍 `hud/*.html` 不许再链到这三页**。
- 改写：`tests/test_r47_drive_entry.py` 的驾驶舱入口卡断言 → 改成「驾驶舱页不许回来 + 首页必须有进世界入口」。
- 相关族回归：`pytest -q -k "micro or entity or bench or hud or r47 or r43 or r65 or mail"` → **161 passed**。
- 截图：`docs/screenshots/r263-a-xls.png`、`r263-b-compliance.png`、`r263-c-home.png`、
  `r263-d-compliance-hint.png`。

## 六、还开着的（事实）

- 合规 8/9：等你拿到真实备案号。
- `hud/universe.html`（2D 星图）仍按 R242「撤下但保留 + 说明条」处理，没删；要不要也删，等你一句。
- `app/micro.py` / `app/entity.py` / `/api/micro/*` / `/api/entity/*` 保留（引擎在用），如果你要连引擎一起清，说一声我连测试一起收。

## 七、测试（全量 678 s，日志 `D:\ai-workbench-data\pytest-r263.log`）

- 首跑 **40 failed / 1005 passed**。逐条比对基线（38 条是本项目历史失败族：`test_fs_edit`/`test_fs_ops`
  的授权根目录环境依赖、`test_evolve*`、`test_ai_copilot*` 的 `needs_confirm`、`test_r7x` 飞行相机、
  `test_r54`/`test_r64`/`test_r94`），本轮/上一轮改动真正带来的是 3 条，都属「测试跟不上实现」，改断言不改功能：
  - `test_r51_copilot_ui::test_markdown_tables_are_rendered` —— R262 把渲染器搬去 `hud/md.js`，
    改为在 md.js 里查 `isTableSep`/`tableHtml`，并加断言「copilot.html 加载了 md.js」。
  - `test_ai_sessions::test_page_ships_markdown_renderer_and_controls` —— `function md(` 已变成
    `const md = (s) => window.WBMD.render(s)`，`codeBlock` 在 md.js；改为分两处断言（渲染能力在 md.js、控件在页面）。
  - `test_ai_chat_r38::test_page_ships_attach_pin_feedback_edit` —— 钉着 `id="attach"`（实测在 `a5eecac`
    版本里就已经是 0 次，属陈旧断言，不是本轮切行切坏的）。上传入口现在的真实标记是 `#plus` + `#pmenu` + `#file`，
    断言已换成这三个。
- 修后复跑：`test_r51_copilot_ui + test_ai_sessions + test_ai_chat_r38 + test_r262_copilot_unify` → **20 passed**；
  `test_hud_shell + test_r47_drive_entry + test_r263_xls_att + test_r261_att_view` → **50 passed**。
- 剩余 37 条全为历史族，与本轮改动无交集，未动。

## 八、备份清理的口径

`D:\wb-backup` 实测 **1.18 GB**（不是 1.5 GB），整目录删除成功，D 盘余量 9.96 GB → 11.14 GB。
代价说明：删掉的是历史库快照（r252/r253/r257-oldC），从现在起回滚只能靠 git，`D:\ai-workbench-data`
里 **没有**本地库快照了。本轮无 schema 变更，所以没有新做快照。
