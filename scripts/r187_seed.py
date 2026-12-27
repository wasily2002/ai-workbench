# -*- coding: utf-8 -*-
"""R187：把真实存在的文档索引进文件库（幂等），并回答「之前中文搜不到是分词坏了还是库存太少」。

背景：R186 发现文件库 11 份文件的原件**全部**指向已清的临时目录，内容搜索只能靠 blob 副本兜底；
语料本身也极小（每份 40–130 字节）。这轮把仓库里真实存在的设计文档导入，让内容搜索有真东西可搜。
"""
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot  # noqa: E402
from app.db import get_conn  # noqa: E402
from app.importer import import_file  # noqa: E402
from app.indexer import search_fts  # noqa: E402

MAX_FILES = int(os.environ.get("R187_MAX", "40"))   # R187_MAX=0 时只探测不导入（幂等复核用）
MAX_BYTES = 220 * 1024

DOCS = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs"))


def existing_paths() -> set:
    with get_conn() as c:
        return {r["original_path"] for r in c.execute(
            "SELECT original_path FROM files WHERE deleted_at IS NULL AND original_path IS NOT NULL")}


def main():
    cands = []
    for p in sorted(glob.glob(os.path.join(DOCS, "*.md"))):
        try:
            sz = os.path.getsize(p)
        except OSError:
            continue
        if sz <= MAX_BYTES:
            cands.append((p, sz))
    cands.sort(key=lambda x: x[1])          # 先导小的：覆盖面优先，不让一份大文档吃掉预算
    have = existing_paths()
    todo = [(p, sz) for p, sz in cands if p not in have][:MAX_FILES]

    print(f"docs 下可导入 {len(cands)} 份；已在库里 {len(cands) - len([1 for p, _ in cands if p not in have])} 份")
    print(f"本轮计划导入 {len(todo)} 份（单份 ≤ {MAX_BYTES // 1024} KB）")

    done, chunks_total, bytes_total = [], 0, 0
    for p, sz in todo:
        try:
            r = import_file(p, source_type="manual")
        except Exception as e:
            print("  ERR", os.path.basename(p), type(e).__name__, e)
            continue
        if not r.get("ok"):
            print("  SKIP", os.path.basename(p), r.get("reason"))
            continue
        done.append((os.path.basename(p), r["file_id"], r["chunks"]))
        chunks_total += r["chunks"] or 0
        bytes_total += sz

    print(f"导入完成：{len(done)} 份 / {bytes_total/1024:.0f} KB / {chunks_total} 个分块")
    for name, fid, ch in done[:8]:
        print(f"  #{fid} {name} -> {ch} 块")

    with get_conn() as c:
        nf = c.execute("SELECT COUNT(*) n FROM files WHERE deleted_at IS NULL").fetchone()["n"]
        nc = c.execute("SELECT COUNT(*) n FROM chunks").fetchone()["n"]
    print(f"库现状：{nf} 份文件 / {nc} 个分块")

    print("\n== 关键词探测（同一批词，对比 R186 只有 demo 时）==")
    for w in ["台账", "报价", "客户", "工作台", "规则", "接口", "副驾", "路由", "三分量", "验收"]:
        hits = search_fts(w, limit=40) or []
        files = {h["file_id"] for h in hits}
        print(f"  {w:<6} -> {len(hits):>3} 块 / {len(files):>3} 个文件")

    print("\n== 走一遍内容搜索（用户视角）==")
    for w in ["台账", "报价", "规则"]:
        r = ai_copilot.search_content(w, limit=10)
        print(f"  「{w}」-> total={r['total']} mirrored={r['mirrored']} skipped={r['skipped']}")
        for x in r["items"][:2]:
            print(f"     - {x['name']} | {x['kind']} | {x['path'][:78]}")
            print(f"       {x['sub'][:80]}")

    print("\n== 幂等：库里不应出现同路径重复条目 ==")
    with get_conn() as c:
        dup = c.execute(
            "SELECT original_path, COUNT(*) n FROM files WHERE deleted_at IS NULL "
            "AND original_path IS NOT NULL GROUP BY original_path HAVING n > 1").fetchall()
    print(f"  重复路径条目：{len(dup)} 组" + (f" -> {[dict(r) for r in dup[:3]]}" if dup else ""))
    have2 = existing_paths()
    again = [p for p, _ in cands if p not in have2][:MAX_FILES]
    print(f"  本轮导入的 40 份是否都已在库里：{sum(1 for p, _ in todo if p in have2)}/{len(todo)}")
    print(f"  尚未导入的剩余：{len(again)} 份")
    ok = not dup and all(p in have2 for p, _ in todo)
    print("RESULT " + ("SEED-OK" if ok else "SEED-FAIL"))


main()
