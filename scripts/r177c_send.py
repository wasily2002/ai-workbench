"""SMTP 端到端自测：用当前账号给自己发一封，再走一次收信看能不能拿回来。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
subj = "R177c 发信自测 %d" % int(time.time())
body = "这封是工作台邮件功能的自测信。\n\n发送链路：SMTP %s:%s (%s)\n收信链路：POP3 兜底\n\n如果你在收件箱里看到这行字，说明收发两条链路都是真的。" % (
    acc["smtp_host"], acc["smtp_port"], acc["smtp_mode"])
try:
    r = M.mail_send({"account_id": acc["id"], "to": acc["email"], "subject": subj, "body": body})
    if not r.get("ok"):
        raise RuntimeError(r.get("error"))
    print("SEND OK ->", acc["email"], "|", subj, "|", r.get("smtp_message_id"))
except Exception as e:
    print("SEND FAIL", type(e).__name__, e)
    raise SystemExit(1)

added, proto, err = M._sync_account(acc, limit=6)
print("sync:", proto, "added:", added)
with get_conn() as c:
    row = c.execute("SELECT id, subject, from_addr, sent_at FROM mail_msgs WHERE subject LIKE ? ORDER BY id DESC LIMIT 1",
                    (subj + "%",)).fetchone()
    print("found in db:", dict(row) if row else None)
    print("total:", c.execute("SELECT count(*) c FROM mail_msgs").fetchone()["c"])
