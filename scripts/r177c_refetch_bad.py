"""删掉内容解码仍不对的那封（#23 群发广告，GBK 冒充 utf-8）并重拉，再全量重算文本。"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import html as html_mod

from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
    rows = [dict(r) for r in c.execute(
        "SELECT id, from_addr, body_text FROM mail_msgs WHERE account_id=?", (acc["id"],)).fetchall()]
bad = [r["id"] for r in rows if (r["body_text"] or "").count("\ufffd") > 2]
print("bad ids:", bad)
with get_conn() as c:
    for i in bad:
        c.execute("DELETE FROM mail_atts WHERE msg_id=?", (i,))
        c.execute("DELETE FROM mail_msgs WHERE id=?", (i,))
    c.commit()
added, proto, err = M._sync_account(acc, limit=16)
print("refetch:", proto, added)

# 全量重算
fixed = 0
with get_conn() as c:
    for r in [dict(x) for x in c.execute("SELECT id, body_text, body_html, snippet FROM mail_msgs").fetchall()]:
        h = r["body_html"] or ""
        t = r["body_text"] or ""
        nt = M._html_to_text(h) if h else html_mod.unescape(t)
        ns = re.sub(r"\s+", " ", nt)[:240]
        if nt != t or ns != (r["snippet"] or ""):
            c.execute("UPDATE mail_msgs SET body_text=?, snippet=? WHERE id=?", (nt, ns, r["id"]))
            fixed += 1
    c.commit()
print("recomputed:", fixed)
with get_conn() as c:
    for r in c.execute("SELECT id, from_name, subject, snippet FROM mail_msgs ORDER BY sent_at DESC LIMIT 5"):
        print(" #%s %s | %s | %s" % (r["id"], r["from_name"], (r["subject"] or "")[:30], (r["snippet"] or "")[:70]))
