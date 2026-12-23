"""R80：离线建/续建段向量索引。

用法（在仓库根、`.venv` 下）：
    python scripts/r80_build_sem_index.py [--limit N] [--batch 8] [--rebuild] [--stats]

可随时 Ctrl+C 中断，下次从断点续：已落库的段按 `模型名 + 文本 sha1` 跳过。
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import sem_index  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--ext", default=".md", help="只编这些扩展名（逗号分隔；all 表示全部）")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()

    if a.stats:
        print(sem_index.stats())
        return 0
    exts = () if a.ext.strip().lower() == "all" else tuple(
        e.strip() for e in a.ext.split(",") if e.strip())
    print("idx:", sem_index.db_path())
    print("model:", sem_index.model_tag())
    print("exts:", exts or "all")
    t0 = time.time()
    r = sem_index.build(limit=a.limit or None, batch=a.batch, rebuild=a.rebuild, exts=exts,
                        log=lambda s: print(s, flush=True))
    print(r, f"wall={time.time()-t0:.0f}s")
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
