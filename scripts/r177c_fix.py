"""把库里标题/发件人乱码的那几封删掉后重拉（POP3 UIDL 去重，删了才会重取）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
    bad = [dict(r) for r in c.execute(
        """SELECT id, uid, from_name, subject FROM mail_msgs WHERE account_id=?""", (acc["id"],)).fetchall()]
def looks_bad(s):
    if not s:
        return False
    return sum(1 for ch in s if ch in "\ufffd") > 0 or ("\u00e0" <= s[0] <= "\u00ff")
ids = [b["id"] for b in bad if looks_bad(b["subject"]) or looks_bad(b["from_name"])]
print("drop:", [(b["id"], b["subject"][:20]) for b in bad if b["id"] in ids])
with get_conn() as c:
    for i in ids:
        c.execute("DELETE FROM mail_atts WHERE msg_id=?", (i,))
        c.execute("DELETE FROM mail_msgs WHERE id=?", (i,))
    c.commit()
added, proto, err = M._sync_account(acc, limit=14)
print("refetch:", proto, "added:", added)
with get_conn() as c:
    for r in c.execute("""SELECT id, from_name, subject FROM mail_msgs WHERE account_id=?
                          ORDER BY sent_at DESC LIMIT 14""", (acc["id"],)):
        print("  #%s %s | %s" % (r["id"], r["from_name"], r["subject"][:48]))
