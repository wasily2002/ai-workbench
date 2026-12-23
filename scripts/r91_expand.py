"""R91：关联词扩展（同段共现）的实测，结果落 eval/results/r91-expand.json。

结论先行：这是**负结果**。`always` 把 hit@3 从 11 抬到 12（24 条域内题），三档权重一致；
`fallback`（一条都没召回到才扩）恒为 11——因为这条题集的失败形态是"召回到了错的"，
不是"什么都没召回到"。扩出来的邻居肉眼可见是噪声（「限速」→ 用尽 / burst / 突发）。
故默认关闭，保留开关以便复现。

跑法：
    $env:COGNITION_WEB="0"; $env:COGNITION_SEM="0"
    & ".venv\\Scripts\\python.exe" scripts\\r91_expand.py
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("COGNITION_WEB", "0")
os.environ.setdefault("COGNITION_SEM", "0")

from app import cognition as c  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "eval", "datasets")
OUT = os.path.join(BASE, "eval", "results", "r91-expand.json")


def load(fn):
    with open(os.path.join(DATA, fn), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def measure(k=3):
    hit = 0
    for r in POS:
        blob = json.dumps(c.doc_lookup(r["query"], k=k), ensure_ascii=False).lower()
        if any(e.lower() in blob for e in r["expect"]):
            hit += 1
    fp = [r["query"] for r in NEG if c.doc_lookup(r["query"], k=k)]
    return hit, fp


POS = [r for r in load("cognition_calib.jsonl") if r.get("label") == 1]
NEG = [r for r in load("cognition_calib.jsonl") if r.get("label") == 0]
NEG += load("cognition_negatives.jsonl")


def main():
    c.doc_lookup("预热", k=1)
    cooc = c._DOC_INDEX.get("cooc") or {}
    out = {"corpus": {"sections": c._DOC_INDEX.get("tok_n"), "cooc_terms": len(cooc)},
           "samples": {"pos": len(POS), "neg": len(NEG)}, "grid": [], "neighbours": {}}
    for mode in ("off", "fallback", "always"):
        for w in (0.35, 0.55, 0.80):
            os.environ["COGNITION_EXPAND_MODE"] = mode
            c.EXPAND_W = w
            hit, fp = measure()
            cell = {"mode": mode, "expand_w": w, "hit@3": hit, "neg_hit": len(fp)}
            out["grid"].append(cell)
            print(cell)
    os.environ["COGNITION_EXPAND_MODE"] = "off"
    c.EXPAND_W = 0.55
    # 把几条典型问句扩出来的邻居也落盘：负结果要能被别人复核"扩的是什么"
    for q in ("限速用的什么算法", "数据库写入被锁是什么原因", "真机调试怎么连设备",
              "工作台主色是什么蓝色"):
        known, _unseen = c._query_terms(q)
        out["neighbours"][q] = sorted(c._expand_terms(known, set(known)))
    out["default"] = {"mode": c.EXPAND_MODE, "expand_w": c.EXPAND_W,
                      "max": c.EXPAND_MAX, "min_co": c.EXPAND_MIN_CO,
                      "min_pmi": c.EXPAND_MIN_PMI}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("neighbours:", json.dumps(out["neighbours"], ensure_ascii=False))
    print("written", OUT)


if __name__ == "__main__":
    main()
