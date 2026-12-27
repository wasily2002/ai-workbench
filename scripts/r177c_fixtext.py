"""把库里已有信件的纯文本正文与摘要重算一遍（之前 HTML 实体没还原，摘要里全是 &#23527;）。"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import html as html_mod

from app.db import get_conn
from app import mail_api as M

fixed = 0
with get_conn() as c:
    rows = [dict(r) for r in c.execute(
        "SELECT id, body_text, body_html, snippet FROM mail_msgs").fetchall()]
    for r in rows:
        html = r["body_html"] or ""
        text = r["body_text"] or ""
        new_text = M._html_to_text(html) if html else html_mod.unescape(text)
        new_snip = re.sub(r"\s+", " ", new_text)[:240]
        if new_text != text or new_snip != (r["snippet"] or ""):
            c.execute("UPDATE mail_msgs SET body_text=?, snippet=? WHERE id=?",
                      (new_text, new_snip, r["id"]))
            fixed += 1
    c.commit()
print("rows:", len(rows), "fixed:", fixed)
with get_conn() as c:
    for r in c.execute("SELECT id, subject, snippet FROM mail_msgs ORDER BY id DESC LIMIT 6"):
        print(" #%s %s | %s" % (r["id"], (r["subject"] or "")[:26], (r["snippet"] or "")[:60]))
