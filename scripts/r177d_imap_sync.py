"""IMAP 开关打开后：全量 sync 一次，核对「POP3 老记录是否被对账迁移、有没有整箱重复」。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
    before = c.execute("SELECT count(*) c FROM mail_msgs").fetchone()["c"]
    pop3_left = c.execute("SELECT count(*) c FROM mail_msgs WHERE uid LIKE 'pop3:%'").fetchone()["c"]
print("before:", before, "| pop3-uid 行:", pop3_left)

added, proto, err = M._sync_account(acc, limit=200)
print("sync:", proto, "added:", added, "| imap_err:", err)

with get_conn() as c:
    print("total:", c.execute("SELECT count(*) c FROM mail_msgs").fetchone()["c"])
    print("pop3-uid 行:", c.execute("SELECT count(*) c FROM mail_msgs WHERE uid LIKE 'pop3:%'").fetchone()["c"])
    print("--- 按 subject 找重复（>1）")
    dup = c.execute("SELECT subject, count(*) n FROM mail_msgs WHERE folder='inbox' "
                    "GROUP BY subject HAVING n>1").fetchall()
    for d in dup[:10]:
        print("  %sx  %s" % (d["n"], (d["subject"] or "")[:44]))
    print("dup subjects:", len(dup))
    print("--- 最新 5 封")
    for r in c.execute("SELECT id, uid, sent_at, subject FROM mail_msgs WHERE folder='inbox' "
                       "ORDER BY sent_at DESC LIMIT 5"):
        print("  ", r["uid"][:14], r["sent_at"], (r["subject"] or "")[:36])
