"""真实账号收信：IMAP 不通时自动落 POP3，只在本地留副本，不在服务器删信。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db import get_conn
from app import mail_api as M

with get_conn() as c:
    acc = dict(c.execute("SELECT * FROM mail_accounts ORDER BY id DESC LIMIT 1").fetchone())
print("account:", acc["email"])
added, proto, imap_err = M._sync_account(acc, limit=int(sys.argv[1]) if len(sys.argv) > 1 else 8)
print("proto:", proto, "added:", added)
print("imap_err:", (imap_err or "")[:120])
with get_conn() as c:
    rows = [dict(r) for r in c.execute(
        """SELECT id,from_name,from_addr,subject,has_att,sent_at,length(body_html) AS html_len,
                  length(body_text) AS txt_len FROM mail_msgs WHERE account_id=?
           ORDER BY sent_at DESC LIMIT 8""", (acc["id"],)).fetchall()]
    na = c.execute("SELECT COUNT(*) FROM mail_atts WHERE msg_id IN "
                   "(SELECT id FROM mail_msgs WHERE account_id=?)", (acc["id"],)).fetchone()[0]
for r in rows:
    print(f"  #{r['id']} {r['sent_at']} | {r['from_name'] or r['from_addr']} | {r['subject'][:40]} "
          f"| att={r['has_att']} html={r['html_len']} txt={r['txt_len']}")
print("atts on disk:", na)
