# -*- coding: utf-8 -*-
"""R78：二级检索的词形 vs 语义（E1 的第二段）。

问题：只用 IDF 覆盖率（词形）够不够？哪些问题必须靠语义？
装置：8 条「用我自己的话」问本仓库事实的问题（刻意不复用文档原句）+ 3 条域外问题。
      同一批问题跑两遍：COGNITION_RERANK=0（纯词形）与 =1（边界带走句向量精排）。
命中判据：top1 的 snippet 里出现该问题的**期望关键词**（不是文档名，避免自己骗自己）。
输出：docs/r78-retrieval-eval.json
"""
from __future__ import annotations

import json
import os
import sys
import time

os.environ.setdefault("COGNITION_WEB", "0")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# (问题, 期望关键词) —— 关键词是文档里真实出现的词，问题本身是改写过的说法
CASES = [
    ("地形高度到底有几个来源", ["surfaceHeight"]),
    ("什么情况下才会跑去外面找资料", ["惊讶门控"]),
    ("停机坪那块地的颜色渐变怎么做的", ["顶点色"]),
    ("两个实体互相看见需要哪张凭证", ["观测准入"]),
    ("模型怎么知道自己不知道", ["元认知"]),
    ("跑道有多长多宽", ["900"]),
    ("线程池开几个线程跑的推理", ["线程"]),
    ("集群里任务单怎么防止别人偷算力", ["抽样"]),
]

NEG = ["唐朝一共有多少位皇帝", "明天上海的天气怎么样", "量子色动力学的渐近自由怎么证明"]


def run(cg, rerank: bool):
    os.environ["COGNITION_RERANK"] = "1" if rerank else "0"
    cg._RERANK_CACHE["texts"].clear()
    rows = []
    for q, keys in CASES:
        t0 = time.time()
        hits = cg.doc_lookup(q, k=3)
        ms = round((time.time() - t0) * 1000)
        top = hits[0] if hits else None
        ok = bool(top and any(k in (top["snippet"] + top["title"]) for k in keys))
        rows.append({"q": q, "ok": ok, "ms": ms,
                     "top": None if not top else {"title": top["title"],
                                                  "score": top["score"],
                                                  "via": top.get("via"),
                                                  "snippet": top["snippet"][:120]},
                     "n_hits": len(hits)})
    negs = []
    for q in NEG:
        hits = cg.doc_lookup(q, k=3)
        negs.append({"q": q, "n_hits": len(hits),
                     "top": None if not hits else {"title": hits[0]["title"],
                                                   "score": hits[0]["score"],
                                                   "via": hits[0].get("via")}})
    n = len(CASES) or 1
    return {
        "hit1": round(sum(1 for r in rows if r["ok"]) / n, 3),
        "ms_median": sorted(r["ms"] for r in rows)[len(rows) // 2],
        "via_semantic": sum(1 for r in rows if (r["top"] or {}).get("via") == "semantic"),
        "rows": rows,
        "negatives": negs,
        "neg_false_positive": sum(1 for r in negs if r["n_hits"]),
    }


def main():
    from app import cognition as cg
    cold = time.time()
    cg._corpus()
    base = run(cg, rerank=False)
    warm = run(cg, rerank=True)      # 第一次会捎带模型冷启动
    rep = {
        "n_cases": len(CASES), "n_negatives": len(NEG),
        "baseline_lexical": base, "with_rerank": warm,
        "delta_hit1": round(warm["hit1"] - base["hit1"], 3),
        "index_s": round(cold and (time.time() - cold), 1),
        "note": "问题全部改写，不复用文档原句；命中判据是期望关键词出现在 top1 片段里。",
    }
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "docs", "r78-retrieval-eval.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    print(f"hit@1  词形={base['hit1']}  语义={warm['hit1']}  Δ={rep['delta_hit1']}")
    print(f"延迟  词形中位 {base['ms_median']} ms   语义中位 {warm['ms_median']} ms   "
          f"语义通道命中 {warm['via_semantic']}")
    print(f"负样本误命中 词形={base['neg_false_positive']}/{len(NEG)}  语义={warm['neg_false_positive']}/{len(NEG)}")
    for a, b in zip(base["rows"], warm["rows"]):
        print(f"  {'✓' if b['ok'] else '×'} {a['ok'] and '✓' or '×'}->{'✓' if b['ok'] else '×'} "
              f"{(b['top'] or {}).get('title', '-')[:34]:36s} {(b['top'] or {}).get('via', '-')}  {b['q']}")


if __name__ == "__main__":
    main()
