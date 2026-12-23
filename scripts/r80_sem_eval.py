"""R80 评测：词形 / 离线段向量 / 二者合流，在同一批题上比较命中与延迟。

题面来自 `eval/datasets/cognition_{paraphrase,repeat,negatives}.jsonl`；结果落
`eval/results/r80-sem-eval.json`。判据与 R78 一致：**期望关键词出现在 top1 片段里**
（不看文档名），负样本要求「一条都不命中」。

用法：
    python scripts/r80_sem_eval.py                 # 三种口径
    python scripts/r80_sem_eval.py --calibrate     # 扫对比度门槛，输出分离度
"""

import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DS = os.path.join(ROOT, "eval", "datasets")
OUT = os.path.join(ROOT, "eval", "results")


def _load(fn: str) -> list[dict]:
    p = os.path.join(DS, fn)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def _cases() -> list[dict]:
    rows = []
    for fn in ("cognition_paraphrase.jsonl", "cognition_repeat.jsonl"):
        for r in _load(fn):
            rows.append({"id": r["id"], "query": r["query"],
                         "expect": list(r.get("expect_any") or r.get("expect") or [])})
    return rows


def _hit(snippet: str, expect: list[str]) -> bool:
    if not expect:
        return bool(snippet)
    return any(k and k in (snippet or "") for k in expect)


def run(calibrate: bool = False) -> int:
    from app import cognition as cg, sem_index

    st = sem_index.stats()
    print("sem index:", st)
    if not st.get("ready"):
        print("!! 索引未就绪：先跑 scripts/r80_build_sem_index.py")
        return 2

    cases = _cases()
    negs = _load("cognition_negatives.jsonl")
    res = {"sem_index": st, "cases": cases, "negatives": [n["query"] for n in negs]}

    # --- 1. 纯词形（把语义索引临时关掉）
    os.environ["COGNITION_SEM"] = "0"
    lex_lat, lex_hit = [], 0
    for c in cases:
        t0 = time.time()
        hits = cg.doc_lookup(c["query"], k=1)
        lex_lat.append((time.time() - t0) * 1000)
        ok = bool(hits) and _hit(hits[0]["snippet"], c["expect"])
        c["lexical"] = {"hit": ok, "title": hits[0]["title"] if hits else ""}
        lex_hit += ok
    lex_neg = sum(1 for n in negs if cg.doc_lookup(n["query"], k=1))
    print(f"词形      hit@1={lex_hit}/{len(cases)}  负样本={lex_neg}/{len(negs)}  "
          f"中位 {statistics.median(lex_lat):.1f} ms")

    # --- 2. 纯语义（只看段向量索引，不用词形）
    os.environ["COGNITION_SEM"] = "1"      # sem_index.search 自身受这个开关门控
    sem_hit, sem_lat, rows = 0, [], []
    for c in cases:
        t0 = time.time()
        s = sem_index.search(c["query"], k=1)
        sem_lat.append((time.time() - t0) * 1000)
        top = (s.get("hits") or [{}])[0]
        ok = bool(top) and _hit(top.get("text", ""), c["expect"])
        rows.append({"id": c["id"], "query": c["query"], "contrast": top.get("contrast"),
                     "cos": top.get("cos"), "path": top.get("path"), "hit": ok,
                     "median": s.get("median")})
        sem_hit += ok
    sem_neg = 0
    neg_rows = []
    for n in negs:
        s = sem_index.search(n["query"], k=1)
        top = (s.get("hits") or [{}])[0]
        neg_rows.append({"id": n["id"], "query": n["query"],
                         "contrast": top.get("contrast"), "median": s.get("median")})
        if (top.get("contrast") or 0) >= cg.SEM2_MIN_CONTRAST:
            sem_neg += 1
    print(f"语义索引  hit@1={sem_hit}/{len(cases)}  负样本={sem_neg}/{len(negs)}  "
          f"中位 {statistics.median(sem_lat):.0f} ms")

    # --- 2b. 语义的候选召回（r@1/3/8）：区分「排序不行」与「压根没捞到」
    recall = {1: 0, 3: 0, 8: 0}
    for c in cases:
        s = sem_index.search(c["query"], k=8)
        hs = s.get("hits") or []
        for kk in recall:
            if any(_hit(h.get("text", ""), c["expect"]) for h in hs[:kk]):
                recall[kk] += 1
    print(f"语义召回  r@1={recall[1]}/{len(cases)}  r@3={recall[3]}/{len(cases)}  "
          f"r@8={recall[8]}/{len(cases)}")

    # --- 3. 合流（词形 + 语义索引）
    os.environ["COGNITION_SEM"] = "1"
    uni_lat, uni_hit, via = [], 0, {}
    for c in cases:
        t0 = time.time()
        hits = cg.doc_lookup(c["query"], k=1)
        uni_lat.append((time.time() - t0) * 1000)
        ok = bool(hits) and _hit(hits[0]["snippet"], c["expect"])
        c["union"] = {"hit": ok, "title": hits[0]["title"] if hits else "",
                      "via": hits[0]["via"] if hits else ""}
        via[hits[0]["via"] if hits else "-"] = via.get(hits[0]["via"] if hits else "-", 0) + 1
        uni_hit += ok
    uni_neg = sum(1 for n in negs if cg.doc_lookup(n["query"], k=1))
    print(f"合流      hit@1={uni_hit}/{len(cases)}  负样本={uni_neg}/{len(negs)}  "
          f"中位 {statistics.median(uni_lat):.0f} ms  via={via}")

    def p95(xs):
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(0.95 * len(xs)))]

    res.update({
        "lexical": {"hit@1": lex_hit / max(len(cases), 1), "neg_hits": lex_neg,
                    "p50_ms": round(statistics.median(lex_lat), 1), "p95_ms": round(p95(lex_lat), 1)},
        "semantic": {"hit@1": sem_hit / max(len(cases), 1), "neg_hits": sem_neg,
                     "recall@1": recall[1] / max(len(cases), 1),
                     "recall@3": recall[3] / max(len(cases), 1),
                     "recall@8": recall[8] / max(len(cases), 1),
                     "p50_ms": round(statistics.median(sem_lat), 1), "p95_ms": round(p95(sem_lat), 1),
                     "detail": rows},
        "union": {"hit@1": uni_hit / max(len(cases), 1), "neg_hits": uni_neg,
                  "p50_ms": round(statistics.median(uni_lat), 1), "p95_ms": round(p95(uni_lat), 1),
                  "via": via},
        "negatives_detail": neg_rows,
    })

    if calibrate:
        # 门槛必须同时看「放弃率」与「命中率」：只看正样本对比度是否超线，
        # 会把「所有查询都超线」误读成「全命中」（R80 第一次扫就踩了这个坑）。
        pos = [(r["contrast"], bool(r["hit"])) for r in rows if r.get("contrast") is not None]
        neg = [r["contrast"] for r in neg_rows if r.get("contrast") is not None]
        print("\n对比度门槛扫描（正样本保持命中 / 负样本误命中）")
        best = None
        for t in [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75]:
            p = sum(1 for c, h in pos if c >= t and h)
            n = sum(1 for x in neg if x >= t)
            print(f"  {t:.2f}   命中 {p}/{len(pos)}   误命中 {n}/{len(neg)}")
            if n == 0 and (best is None or p > best[1]):
                best = (t, p)
        if best:
            print(f"→ 负样本 0 误命中下最高命中：门槛 {best[0]:.2f}，{best[1]}/{len(pos)}")
        else:
            print("→ 不存在这样的门槛：正样本命中与负样本误命中的对比度区间重叠")
        res["calibrate"] = {"pos": [[c, h] for c, h in pos], "neg_contrast": neg,
                            "best": best}

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "r80-sem-eval.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("\n写入", os.path.join(OUT, "r80-sem-eval.json"))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibrate", action="store_true")
    raise SystemExit(run(ap.parse_args().calibrate))
