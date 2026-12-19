import os, sys
sys.path.insert(0, os.getcwd())
from app.db import apply_migrations, migration_status

if __name__ == "__main__":
    r = apply_migrations()
    print(f"applied={len(r['applied'])} skipped={len(r['skipped'])} failed={len(r['failed'])}")
    for f in r["failed"]:
        print("  FAIL", f[0], f[1])
    print(migration_status())
    sys.exit(1 if r["failed"] else 0)
