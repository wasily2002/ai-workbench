# -*- coding: utf-8 -*-
"""R84 / 论文 E2：快记忆容量扫描——「脑子小、外存大」到底成不成立。

用户提的那个比喻：大脑本来就是这么大，学的是"怎么学"；知识超出手边容量就去外面找，
不必都记在脑子里。这不是口号，可以量：把"快记忆"做成一个有容量上限的 LRU，
超限就淘汰；被淘汰的查询下次回来，就得走外存检索（docs/ 语料，真实 IDF 匹配）。

于是有三个可观测量随容量变化的曲线：
  - 正确率（快记忆命中直接算对；外存检索按评测集 expect 判对错）
  - 外部检索次数（成本）
  - 单次问答时延

如果"容量只影响成本、几乎不影响正确率"，那句比喻就站得住；反之就该老老实实扩容。

诚实声明：这是一条探针（16 条查询 × 4 轮 = 64 次访问），不是基准测试；
数值只说明机制方向，论文里按同样口径标注。
"""
from __future__ import annotations

import json
import os
import random
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "eval", "results", "r84-capacity.json")
ROUNDS = 4
CAPS = [1, 2, 4, 8, 16, None]          # None = 不限（理想化的"什么都记得住"）


def load_queries():
    qs = []
    for name in ("cognition_repeat", "cognition_paraphrase"):
        path = os.path.join(ROOT, "eval", "datasets", name + ".jsonl")
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    qs.append(json.loads(line))
    return qs


def is_correct(item, hits):
    if not hits:
        return False
    # doc_lookup 的返回字段是 `snippet`（R84 踩过：写成 text 会让正确率全 0）
    text = " ".join(str(h.get("snippet", "")) for h in hits)
    if item.get("expect"):
        return item["expect"] in text
    return any(x in text for x in item.get("expect_any", []))


def run(cap, stream, doc_lookup):
    """模拟一条访问流：命中快记忆就直接答，否则走外存检索。"""
    store = {}                      # query -> answer hits
    order = []                      # LRU 顺序（最旧在前）
    hits_mem = hits_doc = correct = 0
    doc_calls = 0
    lat = []
    for item in stream:
        q = item["query"]
        t0 = time.perf_counter()
        if q in store:
            hits = store[q]
            hits_mem += 1
        else:
            hits = doc_lookup(q, k=3)
            doc_calls += 1
            hits_doc += 1
            store[q] = hits
            order.append(q)
            if cap is not None and len(store) > cap:
                # LRU 淘汰：容量就是"脑子这么大"，装不下就得忘
                old = order.pop(0)
                store.pop(old, None)
        lat.append((time.perf_counter() - t0) * 1000.0)
        if is_correct(item, hits):
            correct += 1
    n = len(stream)
    return {"cap": cap, "n": n, "correct_rate": round(correct / n, 4),
            "memory_served": round(hits_mem / n, 4), "doc_calls": doc_calls,
            "doc_share": round(doc_calls / n, 4),
            "p50_ms": round(statistics.median(lat), 1),
            "p95_ms": round(sorted(lat)[int(n * 0.95) - 1], 1)}


def main():
    from app import cognition
    qs = load_queries()
    stream = []
    rnd = random.Random(84)
    for r in range(ROUNDS):
        batch = qs[:]
        rnd.shuffle(batch)
        stream.extend(batch)
    rows = [run(cap, stream, cognition.doc_lookup) for cap in CAPS]
    out = {"queries": len(qs), "rounds": ROUNDS, "visits": len(stream), "rows": rows}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"查询 {len(qs)} 条 · {ROUNDS} 轮 · 共 {len(stream)} 次访问")
    print(f"{'容量':>6} {'正确率':>8} {'记忆命中':>9} {'外存调用':>9} {'P50ms':>8}")
    for r in rows:
        cap = "不限" if r["cap"] is None else r["cap"]
        print(f"{cap:>6} {r['correct_rate']*100:7.1f}% {r['memory_served']*100:8.1f}%"
              f" {r['doc_calls']:9d} {r['p50_ms']:8.1f}")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
