import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn

with get_conn() as c:
    print("msgs:", c.execute("SELECT count(*) c FROM mail_msgs").fetchone()["c"])
    print("has_att=1:", c.execute("SELECT count(*) c FROM mail_msgs WHERE has_att=1").fetchone()["c"])
    print("atts:", c.execute("SELECT count(*) c FROM mail_atts").fetchone()["c"])
    for r in c.execute("SELECT id, from_name, subject, att_names FROM mail_msgs WHERE has_att=1 LIMIT 10"):
        print(" #%s %s | %s | %s" % (r["id"], r["from_name"], (r["subject"] or "")[:40], r["att_names"]))
    print("--- 发件人分布")
    for r in c.execute("SELECT from_name, count(*) n FROM mail_msgs GROUP BY from_name ORDER BY n DESC LIMIT 12"):
        print("  %-24s %s" % ((r["from_name"] or "")[:24], r["n"]))
