"""R201：建/续建文件分块的向量索引（`/api/search` 的语义那一路）。

用法：
    python scripts/r201_build_vec.py                # 增量建全量（已建过的段落跳过）
    python scripts/r201_build_vec.py 200            # 只建前 200 段（先试试耗时）
    python scripts/r201_build_vec.py --rebuild      # 整体废弃重建（换嵌入模型后用）
    python scripts/r201_build_vec.py --stats        # 只看现状
    python scripts/r201_build_vec.py --purge        # 清掉指向已删文件/历史版本的向量

可中断：Ctrl+C 后重跑会从没建完的地方继续（按 `模型+文本 sha1` 去重）。
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main(argv):
    from app import chunk_index

    if "--stats" in argv:
        print(chunk_index.stats())
        return 0
    if "--purge" in argv:
        print({"purged": chunk_index.purge_missing(), **chunk_index.stats()})
        return 0

    rebuild = "--rebuild" in argv
    limit = None
    for a in argv[1:]:
        if a.isdigit():
            limit = int(a)

    t0 = time.time()
    print("db:", chunk_index.db_path(), "| model:", chunk_index.model_tag(), flush=True)
    r = chunk_index.build(limit=limit, rebuild=rebuild,
                          log=lambda s: print(s, flush=True))
    print(r)
    print("wall_ms:", int((time.time() - t0) * 1000))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
