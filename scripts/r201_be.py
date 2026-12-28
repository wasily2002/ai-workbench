"""R201 后端自检：分块向量索引 + 混合召回（FTS ⊕ 向量 RRF）。

隔离：全程用临时 `WORKBENCH_WORKSPACE=D:\\wbshots\\r201ws`，不碰真实库；
      向量库用 `WB_CHUNKVEC_DB` 单独指向，并显式 `WB_LONGMEM_DB` 避开真实长记忆。
断言口径：
  A 索引：build 写入行数 = 应编段数；重复 build 不重复写；stats.ready 需要 model+dim 落地
  B 检索：RRF 融合后 `matched_by` 诚实（fts/vec/both）；同义不同词能靠语义召回到
  C 降级：`WB_CHUNKVEC=0` 时 mode 退回 fts 且结果非空；`?mode=fts` 强制只看字面
  D 清理：purge_missing 清掉已删文件的向量，且不误伤现存段
"""
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WS = r"D:\wbshots\r201ws"
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
os.environ["WORKBENCH_WORKSPACE"] = WS
os.environ["WB_CHUNKVEC_DB"] = os.path.join(WS, "chunkvec.db")
os.environ["WB_LONGMEM_DB"] = os.path.join(WS, "longmem.db")
os.environ["WB_CHUNKVEC"] = "1"

N, F = [0], [0]


def ck(name, ok, extra=""):
    N[0] += 1
    if not ok:
        F[0] += 1
    print(("PASS " if ok else "FAIL ") + f"[{N[0]:02d}] {name}" + (f"  {extra}" if extra else ""))


def main():
    from app.db import apply_migrations
    apply_migrations(verbose=False)
    from app import chunk_index
    from app.importer import import_file
    from app.search_api import hybrid_search

    # ---- 造素材：语义相近但字面不同的三组 ----
    docs = {
        "发票条款.txt": "本单为增值税专用发票，含十三个点的税额，付款期限为验收后三十天。",
        "服务器运维手册.txt": "机房巡检记录：电源模块温度异常时先断电，再更换风扇。",
        "种树方案.txt": "在坡地栽种阔叶乔木，株距三米，需保证根系土球完整。",
    }
    fids = {}
    for name, text in docs.items():
        p = os.path.join(WS, name)
        open(p, "w", encoding="utf-8").write(text)
        r = import_file(p)
        fids[name] = r["file_id"]
        ck(f"导入 {name}", r["ok"] and r["chunks"] >= 1, f"chunks={r.get('chunks')}")

    # ---- A 索引 ----
    t0 = time.time()
    r = chunk_index.build(log=lambda *_: None)
    ms = int((time.time() - t0) * 1000)
    st = chunk_index.stats()
    ck("A1 build 成功且无失败段", r.get("ok") and r.get("failed") == 0, f"encoded={r.get('encoded')} ms={ms}")
    ck("A2 写入行数=应编段数", st["rows"] == r.get("seen"), f"rows={st['rows']} seen={r.get('seen')}")
    ck("A3 stats.ready（model+dim 已落 meta）", st["ready"] and st["dim"] > 0, f"model={st['model']} dim={st['dim']}")
    r2 = chunk_index.build(log=lambda *_: None)
    ck("A4 重复 build 不重写", r2.get("encoded") == 0 and r2.get("skipped") == st["rows"],
       f"encoded={r2.get('encoded')} skipped={r2.get('skipped')}")

    # ---- B 检索 ----
    h = hybrid_search("开票要交多少税费", limit=10)
    ck("B1 语义近义能召回发票段", any("发票" in (x.get("title") or "") for x in h["hits"]),
       f"mode={h['mode']} hits={len(h['hits'])}")
    ck("B2 响应带 mode/matched_by/counts", h["mode"] in ("fts", "vec", "hybrid")
       and all(x.get("matched_by") in ("fts", "vec", "both") for x in h["hits"]),
       f"counts={h['counts']}")
    ck("B3 向量路有诊断数值", h["vec"]["rows"] > 0 and h["vec"]["median"] > 0, str(h["vec"])[:120])
    h2 = hybrid_search("服务器风扇", limit=10)
    top = h2["hits"][0] if h2["hits"] else {}
    ck("B4 字面强命中排第一", "运维" in (top.get("title") or ""), f"top={top.get('title')} src={top.get('matched_by')}")
    ck("B5 字面+语义同时命中标 both", any(x.get("matched_by") == "both" for x in h2["hits"]),
       f"src={[x.get('matched_by') for x in h2['hits'][:4]]}")

    # ---- C 降级 ----
    os.environ["WB_CHUNKVEC"] = "0"
    ck("C1 关闭后 enabled=False", chunk_index.enabled() is False)
    h3 = hybrid_search("服务器风扇", limit=10)
    ck("C2 关闭后 mode=fts 且有结果", h3["mode"] == "fts" and len(h3["hits"]) > 0, f"hits={len(h3['hits'])}")
    os.environ["WB_CHUNKVEC"] = "1"

    from app.search_api import search as api_search
    # 用「风扇」而不是「发票」：jieba 把「专用发票」当一个词，字面查「发票」本来就查不到
    # （这恰恰是向量路存在的理由，见 B1），C3 要验的是"强制字面"这条开关，不是分词质量。
    f = api_search("风扇", limit=5, mode="fts")
    ck("C3 ?mode=fts 强制只看字面", f["mode"] == "fts" and f["counts"]["vec"] == 0 and len(f["hits"]) > 0,
       f"hits={len(f['hits'])}")

    # ---- D 清理 ----
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("UPDATE files SET deleted_at=datetime('now') WHERE id=?", (fids["种树方案.txt"],))
        conn.commit()
    before = chunk_index.stats()["rows"]
    purged = chunk_index.purge_missing()
    after = chunk_index.stats()["rows"]
    ck("D1 purge 清掉已删文件的向量", purged >= 1 and after < before, f"purged={purged} {before}->{after}")
    ck("D2 purge 不误伤现存段", after >= 2, f"after={after}")

    # ---- diagnose 接口含 chunk_index ----
    from app.search_api import diagnose
    d = diagnose("发票")
    ck("E1 diagnose 带 chunk_index 统计", "chunk_index" in d and d["chunk_index"]["rows"] >= 2,
       f"rows={d['chunk_index']['rows']}")

    print(f"\nRESULT {N[0]-F[0]}/{N[0]} PASS, {F[0]} FAIL")
    return 0 if F[0] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
