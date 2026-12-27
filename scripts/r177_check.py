"""R177 附件与 HTML 正文体检：造一封真实的 multipart 邮件（HTML 正文 + 2 个附件 + 追踪像素），
走同一条解析/落盘/接口路径，验证清洗后的 HTML 与下载字节。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import email
import email.policy as email_policy
import urllib.request

from app.db import get_conn
from app import mail_api as M

RAW = """From: =?utf-8?B?5byg6ICB5biI?= <boss@example.com>
To: me@example.com
Subject: =?utf-8?B?6ZmE5Lu25LiOIEhUTUwg5q2j5paH5rWL6K+V?=
Date: Sun, 27 Dec 2026 10:30:00 +0800
Message-ID: <r177-test@example.com>
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="B1"

--B1
Content-Type: multipart/alternative; boundary="B2"

--B2
Content-Type: text/plain; charset="utf-8"

这是纯文本正文。
--B2
Content-Type: text/html; charset="utf-8"

<html><body>
<h2>报价单已更新</h2>
<p>详见附件 <b>quote-2026.xlsx</b>。</p>
<script>alert('should not run')</script>
<img src="http://tracker.example.com/pixel.gif?u=1" width="1" height="1">
<img src="cid:logo123">
<p><a href="javascript:alert(1)">点我</a></p>
<a href="https://example.com/quote">正常链接</a>
</body></html>
--B2--
--B1
Content-Type: application/vnd.ms-excel; name="quote-2026.xlsx"
Content-Disposition: attachment; filename="quote-2026.xlsx"
Content-Transfer-Encoding: base64

UEsDBBQABgAIAAAAIQDummyExcelBytesForTest0000
--B1
Content-Type: image/png; name="logo.png"
Content-Disposition: inline; filename="logo.png"
Content-Transfer-Encoding: base64
Content-ID: <logo123>

iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==
--B1--""".encode("utf-8")

out = []
msg = email.message_from_bytes(RAW, policy=email_policy.default)
text, html, atts = M._body_of(msg)
out.append(f"parse: text={len(text)}B html={len(html)}B atts={[(a[0], a[1], len(a[2]), a[4]) for a in atts]}")

# 先在进程内直接体检 sanitize（不经 HTTP，排除服务版本歧义）
for tag, sv in (("local-off", False), ("local-on", True)):
    s = M._sanitize_html(html, 1, show_imgs=sv)
    out.append(f"{tag}: script={('<script' in s.lower())} onclick={'onclick=' in s.lower()} "
               f"proxy={'/api/mail/img?m=1' in s} cid={'/api/mail/cid?m=1' in s} "
               f"img_hidden={'<img data-hide' in s} jslink={'javascript:' in s.lower()}")

# 造一个临时账号 + 一条邮件记录，走真实落盘与接口
with get_conn() as c:
    c.execute("""INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,
                 smtp_host,smtp_port,smtp_mode,username,secret_enc) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
              ("体检临时", "selftest@example.com", "custom", "127.0.0.1", 993, 1,
               "127.0.0.1", 465, "ssl", "selftest", ""))
    acct_id = c.execute("SELECT MAX(id) FROM mail_accounts").fetchone()[0]
    cur = c.execute("""INSERT INTO mail_msgs(account_id,folder,uid,msgid,from_addr,from_name,
        to_addrs,subject,sent_at,snippet,body_text,body_html,seen,flagged,has_att,size)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (acct_id, "inbox", "SELFTEST-1", "<r177-test@example.com>", "boss@example.com",
         "张老师", "me@example.com", "附件与 HTML 正文测试", "2026-12-27T02:30:00+00:00",
         text[:120], text, html, 0, 0, 1, len(RAW)))
    msg_id = cur.lastrowid
    c.commit()
n = M._ingest_atts(msg_id, atts)
out.append(f"ingest: {n} atts -> {M._att_dir(msg_id)}")

with get_conn() as c:
    rows = [dict(r) for r in c.execute("SELECT id,filename,mime,size,is_inline FROM mail_atts WHERE msg_id=?",
                                       (msg_id,)).fetchall()]
out.append("atts-db: " + json.dumps(rows, ensure_ascii=False))

B = "http://127.0.0.1:8013"
m = json.loads(urllib.request.urlopen(f"{B}/api/mail/msg/{msg_id}").read().decode())
safe = m.get("body_html_safe") or ""
out.append("safe-has-script: " + str("<script" in safe.lower()))
out.append("safe-has-onclick: " + str("onclick=" in safe.lower()))
out.append("safe-img-proxy: " + str("/api/mail/img?m=" in safe))
out.append("safe-img-hidden: " + str('<img data-hide' in safe))
out.append("safe-cid: " + str("/api/mail/cid?m=" in safe))
out.append("safe-js-href: " + str("javascript:" in safe.lower()))
m2 = json.loads(urllib.request.urlopen(f"{B}/api/mail/msg/{msg_id}?imgs=1").read().decode())
out.append("imgs=1 hidden: " + str('<img data-hide' in (m2.get("body_html_safe") or "")))

for a in rows:
    r = urllib.request.urlopen(f"{B}/api/mail/att/{a['id']}", timeout=20)
    body = r.read()
    out.append(f"download {a['filename']}: {r.status} {len(body)}B cd={r.headers.get('content-disposition')}")

try:
    urllib.request.urlopen(f"{B}/api/mail/img?m={msg_id}&u=http://127.0.0.1:8013/api/mail/config")
    out.append("ssrf-guard: FAIL(未拦)")
except urllib.error.HTTPError as e:
    out.append(f"ssrf-guard: {e.code}（内网地址已拦）")

# 清理
with get_conn() as c:
    c.execute("DELETE FROM mail_atts WHERE msg_id=?", (msg_id,))
    c.execute("DELETE FROM mail_msgs WHERE id=?", (msg_id,))
    c.execute("DELETE FROM mail_accounts WHERE id=?", (acct_id,))
    c.commit()
import shutil
shutil.rmtree(M._att_dir(msg_id), ignore_errors=True)
out.append("cleaned")

Path(r"D:\wbshots\r177-check.txt").write_text("\n".join(out), encoding="utf-8")
print("\n".join(out))
