import os, sqlite3, sys
sys.path.insert(0, os.getcwd())
from app.db import DB_PATH

REQUIRED = ["settings", "files", "chunks", "chunks_fts", "orders", "payments", "users",
            "roles", "dataset_licenses", "effect_licenses", "compliance_snapshots",
            "schema_migrations"]

def main():
    if not os.path.exists(DB_PATH):
        print("[FAIL] 数据库不存在:", DB_PATH); sys.exit(1)
    c = sqlite3.connect(DB_PATH)
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    missing = [t for t in REQUIRED if t not in have]
    print(f"表 {len(have)} 个，缺失 {len(missing)}")
    for m in missing:
        print("  [FAIL] 缺表:", m)
    cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    for need in ("totp_secret", "is_minor", "email"):
        if need not in cols:
            print("  [FAIL] users 缺列:", need)
    sys.exit(1 if missing else 0)

if __name__ == "__main__":
    main()
