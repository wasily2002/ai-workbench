import os, sqlite3, sys
sys.path.insert(0, os.getcwd())
from app.db import DB_PATH

# 仅补齐确定的列，不删除、不改类型；执行前请先备份
FIXES = {
    "users": [("email", "TEXT"), ("is_minor", "INTEGER DEFAULT 0"),
              ("totp_secret", "TEXT"), ("totp_enabled", "INTEGER DEFAULT 0")],
    "invoices": [("status", "TEXT DEFAULT 'issued'"), ("red_flush_no", "TEXT")],
}

def main(apply=False):
    c = sqlite3.connect(DB_PATH)
    for table, cols in FIXES.items():
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols:
            if name in have:
                continue
            sql = f"ALTER TABLE {table} ADD COLUMN {name} {typ}"
            print(("[APPLY] " if apply else "[DRY] ") + sql)
            if apply:
                c.execute(sql)
    if apply:
        c.commit()
    print("完成" + ("" if apply else "（未写入，加 --apply 执行）"))

if __name__ == "__main__":
    main("--apply" in sys.argv)
