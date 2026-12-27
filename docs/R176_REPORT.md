# R176 邮件：把你自己的邮箱接进工作台（IMAP 收 / SMTP 发），带联系人、好友

## 先说清一件事：原来的「收件箱」不是邮箱

上一版左侧菜单里那个「收件箱」，后端是 `/api/inbox`，操作的是 `captures` 表——**把网页链接/片段存进工作台给知识库用**，跟邮件没有任何关系。
所以点进去看到三条 URL、点开没正文、界面像空的，是符合它的设计的，但它不该叫"收件箱"，更不该让人以为能收信。本轮做了两件事：

1. 那个页面改名为「网页收藏」，副标题直接写清楚"不是邮件"，挪进「更多入口」；
2. 主菜单第三项换成真正的**邮件**页 `/hud/mail.html`。

## 后端：app/mail_api.py

真实协议，不是模拟：

- **收信**：`imaplib.IMAP4_SSL` 登录 → `UID SEARCH ALL` → 取最近 N 封 `RFC822` → 解析头（RFC2047 解码）、纯文本正文（无则 HTML 去标签）、附件只标 `has_att` 不落盘。已读/未读、发件人、时间、摘要入本地表 `mail_msgs`。
- **发信**：`smtplib`（465 SSL / 587 STARTTLS 两种都支持），`EmailMessage` 带 `From/To/Cc/Subject/Date/In-Reply-To`，登录后 `send_message`。发出的信在本地留一份到 `sent` 文件夹记录。
- **服务商预设 7 家**：QQ、163、126、Gmail、Outlook/Office365、阿里云企业邮、腾讯企业邮，另加「其他（手填 IMAP/SMTP）」。每家带自己的授权码获取指引（QQ/163 要的是**授权码**，不是登录密码——这是最常见的踩坑点）。
- **凭据只在本机**：授权码用 `cryptography.Fernet` 加密，密钥落在 `~/.ai-workbench/mail.key`（0600），接口永远只回 `secret_set: true`，不回明文也不回密文。
- **联系人 / 好友**：`mail_contacts` 存邮箱与备注；好友是"工作台内的用户"——按对方注册时的 `users.email` 找他，生成 `mail_friend_req`，对方在「好友」里同意后双向写进联系人并标 `is_friend`。对方还没注册时，只存联系人并明确告知。

接口：
`GET /api/mail/config`、`POST/DELETE /api/mail/accounts`、`POST /api/mail/accounts/{id}/test`、`POST /api/mail/{id}/sync`、`GET /api/mail/list?folder=inbox|sent&q=`、`GET /api/mail/msg/{id}`、`DELETE /api/mail/msg/{id}`、`POST /api/mail/send`、`GET/POST/DELETE /api/mail/contacts`、`POST /api/mail/friends/request`、`GET /api/mail/friends`、`POST /api/mail/friends/reply`。

## 前端：hud/mail.html + mail.js

三栏（账号与文件夹 / 列表 / 正文），深蓝黑主色 + Noto Sans SC，与工作台其余页同一套。

- 右上四个动作：**写邮件 / 收信 / 邮箱账号 / 好友**。
- 写邮件是自绘弹层（不用浏览器窗口）：发件账号下拉、收件人按回车变 chip（可多个）、主题、正文，发送后显示 SMTP 回执或具体错误。
- 正文页有「回复」（自动 `Re:` 并带上原发件人）与「删除本地副本」（明确写"不影响你邮箱服务器上的信"）。
- 「收信」对每个账号逐个 `sync`，成功报新增几封，失败直接报服务器原文，不做假的"成功"。
- 设置页新增「邮件账号」卡：显示每个账号的连接状态与上次收信时间，并说明授权码从哪来。

## 实测（不是"应该能跑"）

`scripts/r176_check.py`（`D:\wbshots\r176-check.txt`）：

- 无账号时 `sync` → `{"ok": false, "error": "未配置邮箱账号，先到设置里加一个"}`；`send` → `{"ok": false, "error": "未配置邮箱账号"}`。
- 用假授权码添加 QQ 账号，**真的连到了 imap.qq.com 并被 QQ 服务器拒绝**：
  `失败：error: b'[AUTHENTICATIONFAILED] Login fail. Account is abnormal, service is not open, password is incorrect…'`
  —— 这条错误来自腾讯服务器本身，证明收信链路是真实 TLS + 真登录，错误会原样透给用户，不会假装成功。
- 未知邮箱加好友 → 只存联系人并明确回 `这个邮箱还不是工作台用户…`。

`scripts/r176_shot.py`（1440×900）：空态引导、账号弹层（服务商/邮箱/授权码 + 该服务商的授权码指引）、写邮件弹层（收件人 chip 生效）、好友弹层；`mailStat` 在设置页正确显示"还没有邮箱账号"。
截图：`docs/screenshots/r176-{a-empty,b-acc,c-acc-form,d-compose,e-friends}.png`、`docs/screenshots/r176b-settings-mail.png`。

## 要你做的（唯一一步）

打开「邮件 → 邮箱账号」，选服务商、填邮箱、填**授权码**，点「添加并测试」。测试通过后点「收信」，收件箱里出现的就是你邮箱里真实的信；写邮件发出的也是你真邮箱发出的。

## 还没做的

- 附件：目前只标"含附件"，下载要走邮箱客户端（IMAP 附件流式落盘还没做）。
- 邮件 HTML 正文按纯文本渲染（避免外链追踪像素与脚本），没有富文本渲染。
- 好友只到"加关系 + 写信"，还没有站内即时消息（那个走群聊/副驾）。
- 多账号同时收信是串行做的，账号多了要改并行。
