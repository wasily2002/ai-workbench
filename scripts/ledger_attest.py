"""P6-6 事件签名：链上每一行回答两个问题——有没有被改过、谁写/背书的。

用法：
    .\\.venv\\Scripts\\python.exe scripts\\ledger_attest.py --dry-run
    .\\.venv\\Scripts\\python.exe scripts\\ledger_attest.py
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import node_identity  # noqa: E402
from app.db import apply_migrations, get_conn  # noqa: E402
from app.ledger import attest_unsigned, backfill, detect_forks, verify_chain  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--world", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    apply_migrations()
    with get_conn() as conn:
        bf = backfill(conn, args.world, dry_run=args.dry_run)
        if not args.dry_run:
            conn.commit()
        rep = attest_unsigned(conn, args.world, dry_run=args.dry_run)
        if not args.dry_run:
            conn.commit()
        worlds = [r["world_id"] for r in conn.execute(
            "SELECT DISTINCT world_id FROM world_events").fetchall()]
        report = []
        for w in worlds:
            v = verify_chain(conn, w)
            report.append({"world": w, "ok": v["ok"], "count": v["count"],
                           "signed": v.get("signed"), "unsigned": v.get("unsigned"),
                           "error": v["error"], "forks": len(detect_forks(conn, w))})
    print(json.dumps({
        "node_did": node_identity.node_did(),
        "key_path": node_identity.key_path(),
        "backfill": bf,
        "attest": rep,
        "verify": report,
    }, ensure_ascii=False, indent=2))
    return 0 if all(r["ok"] for r in report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
