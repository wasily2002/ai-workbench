"""R177 截图：造一封带 HTML 正文 + 2 个附件的样本信，演示正文渲染、显示图片、纯文本、附件下载。"""
import json
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from wb_shot import wb_session, BASE
from app.db import get_conn
from app import mail_api as M

HTML = """<html><body>
<div style="font-size:15px;color:#dfe9ff">张老师，您好：</div>
<p>附件是<b>本季度报价单</b>，含 12 个 SKU。请重点看第 3 页的加工费口径。</p>
<table border="1" cellpadding="6" style="border-collapse:collapse;font-size:12px">
<tr><th>牌号</th><th>数量</th><th>交期</th></tr>
<tr><td>6061-T6</td><td>40</td><td>7 天</td></tr>
<tr><td>304</td><td>12</td><td>10 天</td></tr>
</table>
<p>示意图：<br><img src="cid:logo123" width="120"></p>
<p>外部图片（默认不加载，挡追踪像素）：<br>
<img src="http://tracker.example.com/pixel.gif?u=1" width="1" height="1"></p>
<blockquote>上封回信：加工费仍按 3.2 元/件走。</blockquote>
<script>alert('XSS 不应执行')</script>
<p><a href="https://example.com/quote">查看在线报价</a> ｜ <a href="javascript:alert(1)">坏链接</a></p>
</body></html>"""

TEXT = "张老师，您好：\n\n附件是本季度报价单，含 12 个 SKU……"

with get_conn() as c:
    # 清掉上一轮留下的演示数据，避免重复堆叠
    for r in c.execute("SELECT id FROM mail_msgs WHERE uid='DEMO-177'").fetchall():
        c.execute("DELETE FROM mail_atts WHERE msg_id=?", (r[0],))
        c.execute("DELETE FROM mail_msgs WHERE id=?", (r[0],))
    c.execute("DELETE FROM mail_accounts WHERE label='演示邮箱'")
    c.execute("""INSERT INTO mail_accounts(label,email,provider,imap_host,imap_port,imap_ssl,
        smtp_host,smtp_port,smtp_mode,username,secret_enc) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
              ("演示邮箱", "demo@example.com", "custom", "127.0.0.1", 993, 1,
               "127.0.0.1", 465, "ssl", "demo", ""))
    acc = c.execute("SELECT MAX(id) FROM mail_accounts").fetchone()[0]
    cur = c.execute("""INSERT INTO mail_msgs(account_id,folder,uid,msgid,from_addr,from_name,
        to_addrs,subject,sent_at,snippet,body_text,body_html,seen,flagged,has_att,size)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (acc, "inbox", "DEMO-177", "<r177-demo@example.com>", "boss@example.com", "张老师",
         "me@example.com", "本季度报价单（含附件）", "2026-12-27T02:30:00+00:00",
         "附件是本季度报价单，含 12 个 SKU", TEXT, HTML, 0, 0, 1, 4096))
    mid = cur.lastrowid
    c.commit()

xlsx = (Path(REPO) / "docs" / "screenshots").parent  # 随便取一个真实小文件做附件样本
blob = b"PK\x03\x04" + b"R177 demo workbook bytes" * 40
logo = Path(r"D:\wbshots\cid-logo.png")
logo_bytes = logo.read_bytes() if logo.exists() else b""
M._ingest_atts(mid, [("本季度报价单.xlsx", "application/vnd.ms-excel", blob, 0, ""),
                     ("logo.png", "image/png",
                      logo_bytes or bytes.fromhex(
                          "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d"
                          "4944415478da63f8cfc0f01f0005050101a5f645400000000049454e44ae426082"), 1, "logo123")])
print("demo msg id", mid)

with wb_session(1440, 900, "r177") as s:
    s.page.goto(BASE + "/hud/mail.html", wait_until="domcontentloaded")
    s.wait("() => !!window.__mail")
    time.sleep(1.2)
    s.js("() => window.__mail.loadList()")
    time.sleep(1.0)
    s.page.click("#list .row >> nth=0")
    time.sleep(2.0)
    s.shot("a-html")

    print("atts:", s.js("() => Array.from(document.querySelectorAll('#atts .att')).map(e => e.textContent.replace(/\\s+/g,' ').trim())"))
    print("has-imgbtn:", s.js("() => !!document.getElementById('rImg')"))

    s.page.click("#rImg")
    time.sleep(2.0)
    s.shot("b-imgs")

    s.page.click("#rPlain")
    time.sleep(0.8)
    s.shot("c-plain")
    s.page.click("#rPlain")

    print("frame-height:", s.js("() => (document.getElementById('rFrame')||{}).style && document.getElementById('rFrame').style.height"))
print("DONE")
