import sqlite3, os
c = sqlite3.connect(os.path.expanduser('~/.ai-workbench/index/metadata.db'))
c.row_factory = sqlite3.Row
for r in c.execute("SELECT id,folder,sent_at,subject,has_att FROM mail_msgs WHERE subject LIKE '%自测%' ORDER BY id"):
    print(dict(r))
print("folder 分布:", [dict(x) for x in c.execute("SELECT folder,count(*) n FROM mail_msgs GROUP BY folder")])
