import sqlite3, os
from pathlib import Path

db = Path(os.path.expanduser("~")) / ".ai-workbench" / "index" / "metadata.db"
c = sqlite3.connect(str(db))
c.row_factory = sqlite3.Row
cols = [r[1] for r in c.execute("PRAGMA table_info(mail_msgs)")]
print("mail_msgs cols:", cols)
print("-- 最近 4 封 mail_msgs")
for r in c.execute("select id,folder,uid,subject,sent_at,from_addr,has_att from mail_msgs order by id desc limit 4"):
    print(dict(r))
print("-- crm_events 最近 5")
for r in c.execute("select id,deal_id,kind,title,msg_id,created_at from crm_events order by id desc limit 5"):
    print(dict(r))
print("-- crm_deals")
for r in c.execute("select id,title,stage,amount,last_in_at,last_out_at,next_follow_at from crm_deals"):
    print(dict(r))
