# R177 邮件：附件下载 + HTML 正文安全渲染

承接 R176「邮件」收尾时我自问的下一步（用户回「需要」）。R176 只能读纯文本正文，附件只标了一句「含附件，请到客户端下载」。本轮把这两块补成真能用。

## 一、附件

- 新表 `mail_atts`（`msg_id / idx / filename / mime / size / path / is_inline / cid`），旧库用 `ALTER TABLE` 补 `cid` 列，老数据不丢。
- 收信时附件解码落盘：`~/.ai-workbench/mail_atts/<msg_id>/<序号>-<安全文件名>`，库里只存路径与元信息。单附件上限 25 MB、单封合计 40 MB，超了只置 `has_att=1` 不落盘。
- **内嵌图（`Content-Disposition: inline` + `Content-ID`）现在也收**：老逻辑只认 `attachment`，带 `filename` 的内嵌图会被整段丢掉，正文里的示意图就永远缺一块。现在 `fname 或 attachment` 都收，`inline` 记 `is_inline=1`，`Content-ID` 记 `cid`。
- 下载：`GET /api/mail/att/{att_id}`，`FileResponse` 带 `Content-Disposition: attachment; filename=...`；文件被清理过则回 410 并提示重新拉取。
- **补拉**：`POST /api/mail/msg/{id}/refetch`。R176 时期收进来的信没有附件记录，点一下就按 UID 回服务器重取原始报文、重解析正文与附件，不用把信删了重收。

## 二、HTML 正文

- `GET /api/mail/msg/{id}` 新增返回：`atts` 列表 + `body_html_safe`（已清洗、可直接喂 iframe）。
- 清洗口径（`_sanitize_html`）：
  - 整块删 `<script>/<iframe>/<object>/<embed>/<form>/<meta>/<link>`；
  - 删所有 `on*` 事件属性、把 `href/src="javascript:..."` 改 `#`；
  - 图片三分类改写：`cid:` → `/api/mail/cid?m=&cid=`（读本地落盘的内嵌图）；`http(s)` → `/api/mail/img?m=&u=` 走本机代理；`data:` 及其余一律抹成空 src 并标 `data-blocked=1`；
  - 删 `srcset`（否则代理白改）；
  - 注入深蓝底 + Noto Sans SC 的样式和 `<base target="_blank">`。
- **默认不加载图片**：所有 `<img>` 加 `data-hide="1"`，追踪像素一个请求都不发。点「显示图片」用 `?imgs=1` 重渲染才放出来。
- 图片代理 `GET /api/mail/img`：本机去拉图（对方拿不到你的 IP），只放行 `image/*`、上限 8 MB、**内网/回环/保留地址一律 403**（防止被拿来当内网跳板）。
- 前端 `hud/mail.js` + `hud/mail.html`：iframe `sandbox="allow-same-origin allow-popups"`（同源可量高度、弹窗可开，但脚本一律不执行）；iframe 高度按正文实测 `scrollHeight` 自适应并轮询 5 秒兜住晚到的图片；「显示图片 / 不显示图片」「纯文本 / 显示 HTML」两个切换；附件区列出文件名 + 大小 + 内嵌标记 + 下载按钮；`has_att` 但 `atts` 为空时自动露出「补拉附件」。

## 三、实测（`scripts/r177_check.py`，输出 `D:\wbshots\r177-check.txt`）

自造一封真实 multipart 报文（HTML 正文 + xlsx 附件 + cid 内嵌 png + 追踪像素 + `<script>` + `javascript:` 链接 + `onclick`），走同一条解析/落盘/接口路径：

| 检查点 | 结果 |
|---|---|
| `_body_of` 解析 | text 8 字，html 307 B，附件 2 个：`quote-2026.xlsx`(33 B, 非内嵌) + `logo.png`(70 B, cid=`logo123`) |
| 落盘 | `~/.ai-workbench/mail_atts/<id>/` 2 个文件，库里 `is_inline` 分别为 0 / 1 |
| `<script>` 是否残留 | False |
| `on*` 事件残留 | False |
| `javascript:` 链接残留 | False |
| 外链图改代理 | True（`/api/mail/img?m=…`） |
| cid 图改内嵌 | True（`/api/mail/cid?m=…&cid=logo123`） |
| 默认隐图 | True（`<img data-hide`） |
| `?imgs=1` 后隐图 | False（放出来） |
| 附件下载 | 200，33 B / 70 B，`Content-Disposition` 带原文件名 |
| 图片代理打自家接口 | 403（内网地址被拦） |

UI 实测（`scripts/r177_shot.py`，造样本信后截图再清理）：
- 附件区读出 2 条：`本季度报价单.xlsx 964 B 下载`、`logo.png 1.0 KB · 内嵌 下载`；
- 「显示图片」后内嵌徽标从 `cid:` 落到 `/api/mail/cid` 真实显示；
- iframe 高度自适应实测 444 px（正文自然高度）；
- 「纯文本」切过去只剩正文文本，再切回来 HTML 恢复。

## 四、已知限制

- 真收发的最后一公里仍缺**你自己的邮箱授权码**——没有它 `sync` 只能回「未配置邮箱账号」。加了账号后这轮的附件/正文链路才在真信上跑。
- 附件不落数据库是刻意的（避免库被撑爆），所以换机器就看不到旧附件，需要 `refetch` 重新从邮箱拉。
- HTML 里的 CSS 只做了必要的收敛（宽度、字号、表格不溢出），复杂的营销邮件排版不会百分百还原，这是安全换来的代价。

## 五、改动文件

- `app/mail_api.py`：`mail_atts` 表 + `_ingest_atts`（收 inline/cid）+ `_body_of` 收内嵌图 + `_sanitize_html(show_imgs)` + `/api/mail/att/{id}`、`/api/mail/cid`、`/api/mail/img`、`/api/mail/msg/{id}/refetch`、`mail_msg` 返回 `atts` + `body_html_safe`。
- `hud/mail.js`：`openMsg(id, showImgs)` 全文重写（附件事/iframe/切图片/切纯文本/补拉）。
- `hud/mail.html`：`.acts/.att/.atthd/.hdoc` 样式。
- `scripts/r177_check.py`、`scripts/r177_shot.py`、`scripts/r177_clean.py`。
- 截图：`docs/screenshots/r177-{a-html,b-imgs,c-plain}.png`。

## 六、截图

- `r177-a-html.png`：默认态，附件两条 + HTML 正文（表格/加粗/引用）已渲染，图片段留白。
- `r177-b-imgs.png`：点「显示图片」后内嵌徽标显形。
- `r177-c-plain.png`：切「纯文本」，回到只有文字的版本。

---

# R177b 补：邮箱添加引导 + 授权码补填

用户回 `a-zheng314@163.com` 后，库里已有一条该邮箱账号，但 `length(secret_enc)=0`——**授权码栏是空的**，所以 163 服务器原样回了
`LOGIN Login error or password error` / `535 authentication failed`。旧界面对这种状态只会说一句「连接失败」，也**没有补填授权码的入口**，填错了只能删号重加。这一轮补这两处。

## 一、后端

- `GET /api/mail/config`：`secret_set` 之前**硬编码为 true**（假状态，界面没法判断到底填没填）。改为按 `length(secret_enc)` 真实返回。
- 新增 `POST /api/mail/accounts/{id}/secret`：只改密文，写完立刻 `_probe()` 测 IMAP+SMTP，`last_error` 由 `_probe` 自己回写。

## 二、引导（用户本轮明确要求）

三处提示，都指向"去哪一步拿授权码"，不再让用户拿登录密码去试：

1. **邮件页右侧首屏**（`renderReadHome`）：无账号 → 三步引导卡（开服务 / 拿授权码 / 填进来）+ 163·QQ·126·Gmail·Outlook 直达设置页链接 + 各服务商一句话路径；有账号但没连通 → 「账号还没连通，暂时收不到信」修复卡，直接点名哪个邮箱差授权码，并给「打开邮箱账号，补填授权码」链接；已连通 → 「左侧选一封信」。
2. **账号弹层底部**（`#aGuide`，随服务商切换）：8 家服务商各有 4 步实操路径（163：网页版 → 设置 → POP3/SMTP/IMAP → 开 IMAP/SMTP（需短信）→ 新增授权密码拿 16 位，只显示一次）+ 直达链接 + 一句坑点（"不是登录密码"／"必须应用专用密码"）。
3. **账号卡**：`未填授权码 · 现在收不了信` / `连接失败` / `连接正常` 三态标签 + 主人话解释（把 `LOGIN error`/`535` 翻成"多半是授权码不对，或邮箱里还没开 IMAP/SMTP"）+ 「补填授权码 / 更换授权码」按钮，点开展开密码框 → 保存并测试 → 成功自动列信。`alert()` 也换成了页面内的 `.msg` 行。

## 三、实测

| 检查点 | 结果 |
|---|---|
| `config.secret_set` | 该 163 账号返回 `false`（此前恒为 true） |
| 首屏修复卡 | 「账号还没连通，暂时收不到信 ｜ a-zheng314@163.com — 还没有填授权码 ｜ … ｜ 打开邮箱账号，补填授权码 ｜ 多半是授权码不对，或邮箱里还没开启 IMAP/SMTP 服务」 |
| 账号卡 | 「未填授权码 · 现在收不了信」+ 真实服务器回执 `LOGIN error or password error` / `535 authentication failed` |
| 补填入口 | 点「补填授权码」→ 密码框 + 「保存并测试」出现（`[data-ssave]` 存在） |
| 切服务商 | 选 `163` → 步骤块列出 4 步与「直达：打开 163 邮箱」；选 `QQ` → 标题变「在 QQ 邮箱 里怎么拿授权码」 |

截图：`r177b-a-home.png`（首屏修复提示）、`r177b-d-guide163.png`（弹层里的 163 四步 + 补填框）、`r177b-c-sec.png`、`r177b-b-acc.png`、`r177b-e-settings.png`（设置页三步说明）。

## 四、仍未解决（需要用户动作）

授权码本身只能你来生成并填入。库里那个账号现在只缺这一串；填完会立刻测，绿字即通，随后我就能跑真信 `sync` 验证附件与 HTML。

---

# R177c 段：163 真实账号打通（POP3 兜底 + 编码修复）

R177b 之后，用户把授权码填进去，账号卡显示 `SMTP OK（253 ms）` 但 `IMAP 失败：LOGIN error or password error`。授权码是对的（SMTP 已过），所以问题不在密码，在**服务端能力**。

## 一、诊断链（三步定位）

| 步骤 | 做法 | 结果 |
|---|---|---|
| 1 | 怀疑网易要求登录前发 `ID` 命令 → 新增 `_imap_id()`（注册 `imaplib.Commands["ID"]`，login 前 `_simple_command("ID", ...)`） | 仍报同样错误，**无效** |
| 2 | `scripts/r177c_pop.py` 分别探 POP3S(995) 与 IMAPS(993) | **POP3 登录成功** `+OK 166 message(s) [5457989 byte(s)]`；IMAP 依旧被拒 |
| 3 | 结论 | 163 的「POP3/SMTP 服务」已开、「IMAP/SMTP 服务」未开。这两个是**独立开关**，各自要短信验证 —— 不是授权码错 |

## 二、后端：POP3S 兜底收信

- `import poplib`；`_pop_host(acc)`：把 `imap.` / `smtp.` 前缀换成 `pop.`（`imap.163.com` → `pop.163.com`）。
- `_sync_pop3(acc, limit)`：POP3S 995 登录 → `uidl()` 建「序号 → UIDL」映射 → 倒序取最后 limit 封 `retr` → **只读不 `DELE`**（服务器一封都不删），靠 `uid="pop3:"+UIDL` 去重 → 落库 + `_ingest_atts`。
- 原 `_sync_account` 改名 `_sync_imap`；新 `_sync_account` 先试 IMAP，失败且 `folder=="INBOX"` 时自动落 POP3，返回 `(added, proto, imap_err)`。
- `_probe()` 扩成三段 `{imap, pop3, smtp}`：IMAP 失败时补探一次 POP3（拿到服务器封数），`ok=(imap_ok or pop3_ok) and smtp_ok`。
- `GET /api/mail/config` 新增 `recv_via`：`imap` / `pop3`，前端据此显示「已通 · 走 POP3 收信」而不是「连接失败」。

## 三、真收信立刻炸出的三个老 bug

IMAP 从来没成功过，所以下面这些代码路径是**第一次被执行**：

1. **`AttributeError: 'tuple' object has no attribute 'addr_spec'`** —— Python 3.12 的 `email.utils.getaddresses()` 返回 `(name, addr)` 元组，旧写法 `a.addr_spec` 全线炸。新增 `_addr_of(a)` / `_addr_list(v)` 兼容两种形态，替换 `_first_addr`、`_addr_list` 与 `_smtp_send` 的收件人解析（发信也踩了同一个坑）。
2. **裸 GBK 邮件头** —— 有信头是 `Subject: [\xc8\xed\xbc\xfe...]`（非 RFC2047 编码），email 按 utf-8 解出满串 U+FFFD，原字永久丢失。新增 `_repair_raw_headers(raw)`：头段不能 utf-8 解但能 gb18030 解时，把含非 ASCII 的头行重包成 `=?gb18030?B?...?=`；地址头只编码显示名、保留 `<addr>` 裸 ASCII。新增 `_parse_msg(raw)` 统一入口，替换全部 4 处 `email.message_from_bytes`。
3. **HTML 实体残留 + charset 谎报** —— 摘要里出现 `&#23527;&#31243;` 一串实体；另有一封繁体广告的 HTML 自称 utf-8 实为 GBK，正文解成 `開�l`。修法：`_html_to_text()` 加 `html.unescape`；新增 `_decode_part(part)`，解出超过 2 个 U+FFFD 就回退原始字节按 `gb18030 → utf-8 → big5` 重试，谁替换符少取谁。

## 四、实测（真实 163 账号，非造样本）

| 检查点 | 结果 |
|---|---|
| POP3 登录 | `+OK 166 message(s) [5457989 byte(s)]`，服务器共 166 封 |
| 首次收信 | `proto: pop3, added: 14`，入库 14 封：网易安全提醒、GitHub CI 失败通知 ×8、「苏灵」群发广告 |
| 账号卡三态 | 黄字「已通 · 走 POP3 收信」+ 三段探测 `IMAP 失败：... / POP3 OK（244 ms，服务器 166 封）/ SMTP OK（193 ms）` |
| 错误话术 | 命中「IMAP 被拒 + POP3 通过」→ 直说两个开关独立、收信不受影响，不再误报「授权码不对」 |
| GBK 裸头修复 | 修前 `[\ufffd\ufffd\ufffd\ufffd]…`，修后 `[软件定制][企业oa定制][小程序开发]…`、`苏灵` |
| 繁体广告正文 | 修前 `南寧小程序開�l,OA系�y開�l`，修后 `南寧小程序開發,OA系統開發,進銷存系統` |
| 重复 sync | UIDL 去重，重复拉取不重复入库 |
| 服务器安全 | 全程只 `RETR` 不 `DELE`，服务器 166 封一封未动 |
| 发信端到端 | `POST /api/mail/send` 自发一封 → `SEND OK`，POP3 6 秒后收回该信（`added: 1`），「已发送」本地留档 1 封 |

截图：`r177c-a-list.png`（15 封真信列表 + 账号卡黄字「POP3 收信」）、`r177c-b-open.png`（网易安全提醒 HTML 正文）、`r177c-c-ci.png`（GitHub CI 通知）、`r177c-d-acc.png`（账号弹层三段探测 + POP3 说明）、`r177c-e-sent.png`（已发送里打开自测信，SMTP 465 ssl 实发）。

## 五、仍未解决

- **想用 IMAP 需要用户动手**：去 163 网页版 → 设置 → POP3/SMTP/IMAP → 开启「IMAP/SMTP 服务」（需短信验证）。不开就一直走 POP3；POP3 的代价是拿不到「文件夹 / 已读标记 / 增量」，每次都要重下载比对（已用 14 封 5.46 MB 的规模验证可接受，信多了会慢）。
- 真信里目前**没有一封带附件**的（14 封全是通知类，`has_att=0`），附件下载仍只有 R177 的自造报文验证。

## 六、R177c-2 补丁：真信附件、时间戳、并发锁

前三项都是「只有真信才会走到」的路径，用 163 真实收信一次跑出来的：

| 问题 | 现象 | 修法 |
|---|---|---|
| 附件入库锁死 | 第一封带附件真信入库即 `sqlite3.OperationalError: database is locked`——`_ingest_atts` 在 `_sync_pop3` 的写事务里又开了第二个 `get_conn()` 写同库 | `_ingest_atts(msg_id, atts, conn=None)`，调用方有事务就复用连接；两处 sync 调用改为 `conn=c` |
| 发信人解析 | `_smtp_send` 也用 `a.addr_spec`，Python 3.12 下 `AttributeError: 'tuple' object has no attribute 'addr_spec'`，发信直接失败 | 收件人改写 `_addr_list()` 再按逗号切 |
| 时间戳差 8 小时 | 自测信 `sent_at` 存成 `05:08Z`（真实 `13:08Z`），列表里被排到最后 | `parsedate_to_datetime` 对 `-0000`/缺时区返回 **naive**，`astimezone(utc)` 会按本机 +8 再减 8；新增 `_sent_at_of(msg)`，naive 一律先 `replace(tzinfo=utc)`，三处解析统一走它 |
| 收信量 | 「收信」按钮写死 `limit=30`，166 封的邮箱只进来 14 封 | 提到 `limit=120` |

### 真信附件端到端（自造 multipart → 真 SMTP 发出 → POP3 收回）
- 发出：`工序卡.csv` 248 B + `r177c-logo.png` 1.0 KB，`SEND OK`。
- 收回：`has_att=1`，`mail_atts` 两条 `text/csv 248B` / `image/png 1061B`。
- 下载：`GET /api/mail/att/18 → 200 248B`、`GET /api/mail/att/19 → 200 1061B`，字节数与源一致。
- 界面：`r177c-f-att.png` —— 正文上方「附件 2 个」，两条各带大小与「下载」按钮。

### 收信吞吐（真实 166 封服务器）
- `limit=120` 一次拉到 102 封新信，耗时 **11.0 s**（含解码 + 附件落盘 + 入库）。
- 再补一次 `limit=200` 把服务器剩余旧信补齐 53 封，库内共 **171～173 封**（含自测信），未读 77。
- 全程只 `RETR` 不 `DELE`，服务器一封未删。

截图：`r177c-a-list.png`（真信列表，时间已正确）、`r177c-f-att.png`（附件信）。

---

# R177d 段：163 IMAP 开关打开后的切换与对账

用户在 163 后台开启「IMAP/SMTP 服务」后，`_probe` 立刻变绿：**IMAP OK（281 ms）/ SMTP OK（314 ms）**。但直接把 IMAP 接上去会有一个隐患：之前 172 封信是靠 POP3 收的，uid 是 `"pop3:UIDL"`；IMAP 用的是服务器 UID（如 `1343884788`），两套 ID 不认识，全量 sync 会把整箱信再插一遍。

## 一、切换时的一次性对账

`_sync_imap` 在插入前多认一层：

1. `uid` 已存在 → 跳过（原逻辑）。
2. `Message-ID` 在同一账户 inbox 里已存在 → 认为同一封，把旧行的 `uid` **改挂**成 IMAP uid（顺手补 msgid），不再新增。
3. `Message-ID` 为空（垃圾信常见）→ 退化为 `subject + sent_at` 匹配 `pop3:%` 老行，同样改挂。

实测：同步前 173 封、其中 172 行是 `pop3:%`；同步后 `pop3:%` 行为 **0**，`added` 只有 **2**（IMAP 独有的两封新信），总数 175。没有出现整箱重复（重复的三个 subject 是服务器里确实有 4 封同名通知）。

## 二、已读态跟服务器对齐

POP3 拿不到了「已读」，所以之前界面上的未读数只是本地自己数的。IMAP 只要一次往返就能拿到整箱标志：

- `UID FETCH 1:* (UID FLAGS)`（只取标志、不下载正文），解析 `\Seen` / `\Flagged` 批量 `UPDATE`。
- 实测一次更新 **174 行**；未读数从虚高的 77 变为服务器真实值（78 未读——163 里这些通知信本来就没读过）。
- 顺带记住一个 imaplib 的坑：只要 FLAGS 时返回的是**裸 bytes**（`b'1 (UID 123 FLAGS (\\Seen))'`），带正文才是 `(meta, body)` 元组，只按元组判断会一行都不更新（首跑 `rows=0` 即此因）。

## 三、界面

- 账号卡从黄字「已通 · 走 POP3 收信」变绿字 **「连接正常（IMAP）」**，`recv_via` 回到 `imap`。
- 侧栏「上次收信」原来直接切 ISO 字符串（显示 UTC 13:31），改为 `fmtLocal()` 转本地 **21:31**。

截图：`r177c-a-list.png`（IMAP 连接正常 + 175 封真信）、`r177c-d-acc.png`（账号卡 IMAP 三段省为单行「连接正常（IMAP）」）。

## 四、当前收信能力对照

| | POP3S（IMAP 未开时） | IMAP（现在） |
|---|---|---|
| 收信 | 可，按 UIDL 去重，每次重下载 | 可，按 UID 增量 |
| 已读 / 星标 | 拿不到 | 跟服务器同步（一次往返） |
| 文件夹 | 只有收件箱 | 可扩展（`_sync_imap` 已带 folder 参数） |
| 删信 | 客户端不删服务器 | 只读连接，同样不动服务器 |
