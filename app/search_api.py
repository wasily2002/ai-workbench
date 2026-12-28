"""检索接口（P0 基线 = FTS5 + jieba，R201 起叠加分块向量做混合召回）。

设计要点：
1. **字面永远在**：FTS 命中不因为向量没建好而消失——`WB_CHUNKVEC=0`、索引未建、模型换掉，
   `/api/search` 都照常返回 FTS 结果，只是 `mode` 退回 `fts`（旧调用方零改动）。
2. **融合用 RRF 而不是加权和**：两路的分数不在同一个量纲（BM25 是负数、余弦 0.8–0.9），
   直接相加等于让余弦一个人说了算。RRF（1/(k+rank)）只比较名次，天然公平。
3. **每条命中的 `matched_by` 必须诚实**：`fts` / `vec` / `both`，前端据此画标签，
   也方便以后查「为什么这条被召回」。
4. 向量路的门槛用**对比度**不用余弦原值：这一族模型余弦整体偏高（实测 median 0.76+），
   绝对阈值会把任何一句都判成相关。
"""
from fastapi import APIRouter, Query

from app.indexer import search_fts, search_filename
from app.ask import ask

router = APIRouter()

RRF_K = 60          # 学界常用值；名次差 1 的贡献差约 1.6%


def hybrid_search(q: str, limit: int = 20, vec_k: int = 12, min_contrast: float = 0.35) -> dict:
    """FTS + 分块向量 → RRF 融合。返回结果与两路的原始诊断信息。"""
    from app import chunk_index

    fts = search_fts(q, limit=max(limit, 20))

    # 对比度门槛在小语料上不成立：只有 3 段时中位数就是「随便两句的中间值」，
    # (cos-median)/(1-median) 的分布没有意义，0.35 会把唯一正确的那段也筛掉。
    # 于是按语料量自适应：<20 段不设门槛，只看余弦排序。
    n_rows = 0
    try:
        n_rows = int(chunk_index.stats().get("rows") or 0)
    except Exception:
        n_rows = 0
    mc = min_contrast if n_rows >= 20 else 0.0

    vec = {"hits": [], "rows": 0, "total_ms": 0, "median": 0.0, "enabled": chunk_index.enabled()}
    if vec["enabled"]:
        vec = chunk_index.search(q, k=vec_k)
        vec["enabled"] = True
        vec["hits"] = [h for h in vec["hits"] if float(h.get("contrast") or 0) >= mc]

    fused: dict[tuple, dict] = {}

    def touch(key, hit):
        it = fused.setdefault(key, {**hit, "_rrf": 0.0, "_src": set()})
        return it

    for rank, h in enumerate(fts):
        key = (h.get("file_id"), h.get("version_id"), h.get("chunk_index"))
        it = touch(key, {"file_id": h.get("file_id"), "version_id": h.get("version_id"),
                         "chunk_index": h.get("chunk_index"), "title": h.get("title") or "",
                         "chunk_text": h.get("chunk_text") or "",
                         "heading_path": h.get("heading_path") or ""})
        it["_rrf"] += 1.0 / (RRF_K + rank + 1)
        it["_src"].add("fts")

    if vec["hits"]:
        # 向量命中要补标题与正文（矩阵里只存了 file_id/version_id/chunk_index）
        from app.db import get_conn
        keys = [(h["file_id"], h["version_id"], h["chunk_index"]) for h in vec["hits"]]
        info = {}
        with get_conn() as conn:
            for fid, vid, ci in keys:
                row = conn.execute(
                    "SELECT c.chunk_text, c.heading_path, f.title FROM chunks c "
                    "LEFT JOIN files f ON f.id=c.file_id "
                    "WHERE c.file_id=? AND c.version_id=? AND c.chunk_index=?",
                    (fid, vid, ci)).fetchone()
                if row:
                    info[(fid, vid, ci)] = dict(row)
        for rank, h in enumerate(vec["hits"]):
            key = (h["file_id"], h["version_id"], h["chunk_index"])
            base = info.get(key)
            if not base:
                continue                      # 向量指向已不存在的分块：不硬塞半条
            it = touch(key, {"file_id": h["file_id"], "version_id": h["version_id"],
                             "chunk_index": h["chunk_index"], "title": base["title"] or "",
                             "chunk_text": base["chunk_text"] or "",
                             "heading_path": base["heading_path"] or "",
                             "cos": h["cos"], "contrast": h["contrast"]})
            it["_rrf"] += 1.0 / (RRF_K + rank + 1)
            it["_src"].add("vec")

    hits = sorted(fused.values(), key=lambda x: -x["_rrf"])[:limit]
    out = []
    for h in hits:
        src = h.pop("_src")
        h["rrf"] = round(h.pop("_rrf"), 6)
        h["matched_by"] = "both" if len(src) == 2 else next(iter(src))
        out.append(h)

    if not vec["enabled"]:
        mode = "fts"
    elif out and all(x["matched_by"] == "fts" for x in out):
        mode = "fts"
    elif out and all(x["matched_by"] == "vec" for x in out):
        mode = "vec"
    elif out:
        mode = "hybrid"
    else:
        mode = "fts" if vec["enabled"] else "fts"

    return {
        "query": q,
        "mode": mode,
        "hits": out,
        "counts": {"fts": len(fts), "vec": len(vec["hits"]),
                   "both": sum(1 for x in out if x["matched_by"] == "both")},
        "vec": {"enabled": vec["enabled"], "rows": vec.get("rows", 0),
                "median": vec.get("median", 0.0), "query_ms": vec.get("query_ms", 0),
                "total_ms": vec.get("total_ms", 0), "min_contrast": mc},
    }


@router.get("/api/search")
def search(q: str, limit: int = 20, mode: str = Query("auto", pattern="^(auto|fts|vec|hybrid)$")):
    """混合召回。`mode=fts` 可强制只看字面（排查「向量是不是在乱召回」）。"""
    if mode == "fts":
        hits = search_fts(q, limit=limit)
        return {"query": q, "mode": "fts", "hits": hits,
                "counts": {"fts": len(hits), "vec": 0, "both": 0},
                "vec": {"enabled": False, "forced": "fts"}}
    return hybrid_search(q, limit=limit)


@router.get("/api/search/files")
def search_files(q: str, limit: int = 20):
    return {"query": q, "hits": search_filename(q, limit=limit)}


@router.get("/api/search/diagnose")
def diagnose(q: str):
    from app import chunk_index
    r = hybrid_search(q, limit=10)
    return {"query": q, "mode": r["mode"], "counts": r["counts"], "vec": r["vec"],
            "fts_hits": len(search_fts(q, 5)), "file_hits": len(search_filename(q, 5)),
            "chunk_index": chunk_index.stats()}


@router.post("/api/ask")
def api_ask(body: dict):
    import time
    from app import metrics
    t0 = time.perf_counter()
    try:
        r = ask(body.get("query", ""))
    except Exception:
        metrics.observe_ask(time.perf_counter() - t0, ok=False)
        raise
    metrics.observe_ask(time.perf_counter() - t0, ok=True)
    return r
