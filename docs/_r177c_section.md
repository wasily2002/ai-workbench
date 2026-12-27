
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
