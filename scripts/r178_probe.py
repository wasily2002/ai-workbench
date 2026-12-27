import sqlite3, os, re
p = os.path.expanduser("~/.ai-workbench/index/metadata.db")
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row
names = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
print("TABLES:", ", ".join(names))
for t in names:
    if re.search(r"order|invoice|contract|pay|deal|crm|contact|client|customer|quote", t):
        cols = [r[1] for r in c.execute("PRAGMA table_info(%s)" % t)]
        n = c.execute("select count(*) c from %s" % t).fetchone()["c"]
        print("\n%s (%d rows): %s" % (t, n, ", ".join(cols)))
