"""删掉时间戳错 8 小时的自测信，重拉一遍（顺带把服务器上剩余的旧信补齐）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
    ids = [r["id"] for r in c.execute(
        "SELECT id FROM mail_msgs WHERE subject LIKE '%自测%'").fetchall()]
    print("drop:", ids)
    for i in ids:
        c.execute("DELETE FROM mail_atts WHERE msg_id=?", (i,))
        c.execute("DELETE FROM mail_msgs WHERE id=?", (i,))
    c.commit()

added, proto, err = M._sync_account(acc, limit=200)
print("sync:", proto, "added:", added)
with get_conn() as c:
    print("total:", c.execute("SELECT count(*) c FROM mail_msgs").fetchone()["c"])
    for r in c.execute("SELECT id, sent_at, subject, has_att FROM mail_msgs WHERE subject LIKE '%自测%' ORDER BY id"):
        print(" ", dict(r))
    print("inbox 最新 5 封：")
    for r in c.execute("SELECT id, sent_at, subject FROM mail_msgs WHERE folder='inbox' ORDER BY sent_at DESC LIMIT 5"):
        print("  ", r["sent_at"], (r["subject"] or "")[:40])
