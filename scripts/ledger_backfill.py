"""把旧版（v1）世界事件按 created_at 重建成可验证的 v2 链。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\ledger_backfill.py            # 全量
    .\\.venv\\Scripts\\python.exe scripts\\ledger_backfill.py --dry-run   # 只算不写
    .\\.venv\\Scripts\\python.exe scripts\\ledger_backfill.py --world w_x
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import apply_migrations, get_conn  # noqa: E402
from app.ledger import backfill, detect_forks, verify_chain  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--world", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    apply_migrations()
    with get_conn() as conn:
        rep = backfill(conn, args.world, dry_run=args.dry_run)
        if not args.dry_run:
            conn.commit()
        worlds = [r["world_id"] for r in conn.execute(
            "SELECT DISTINCT world_id FROM world_events").fetchall()]
        report = []
        for w in worlds:
            v = verify_chain(conn, w)
            report.append({"world": w, "ok": v["ok"], "count": v["count"],
                           "error": v["error"], "forks": len(detect_forks(conn, w))})
    print(json.dumps({"backfill": rep, "verify": report}, ensure_ascii=False, indent=2))
    return 0 if all(r["ok"] for r in report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
