import sqlite3, os
c = sqlite3.connect(os.path.expanduser('~/.ai-workbench/index/metadata.db'))
c.row_factory = sqlite3.Row
rows = c.execute("SELECT id,sent_at,subject,from_name FROM mail_msgs WHERE folder='inbox' ORDER BY sent_at DESC, id DESC LIMIT 8").fetchall()
for r in rows:
    print(r["id"], r["sent_at"], (r["from_name"] or "")[:10], (r["subject"] or "")[:32])
print("--- 各 ID 段最大最小时间")
for r in c.execute("SELECT min(sent_at) a, max(sent_at) b, count(*) n FROM mail_msgs"):
    print(dict(r))
