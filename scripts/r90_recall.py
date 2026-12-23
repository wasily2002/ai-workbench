"""R90 检索召回归因与标定，结果落 eval/results/r90-recall.json。

跑法（Windows / pwsh）：
    $env:COGNITION_WEB="0"; $env:COGNITION_SEM="0"
    & ".venv\\Scripts\\python.exe" scripts\\r90_recall.py

它回答三个问题：
1. 24 条域内题里，答案到底在不在语料里（HIT / MISS / GAP）；
2. 换口径（bigram / tok / bm25）与取几段（k=1..8）能拿回多少；
3. 门槛（DOC_MIN_TOK × RARE_RATIO_TOK）一动，域内命中与域外误答怎么换。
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
OUT = os.path.join(BASE, "eval", "results", "r90-recall.json")


def load(fn):
    with open(os.path.join(DATA, fn), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def hit_of(rows, k):
    n = 0
    for r in rows:
        blob = json.dumps(c.doc_lookup(r["query"], k=k), ensure_ascii=False).lower()
        if any(e.lower() in blob for e in r["expect"]):
            n += 1
    return n


def main():
    c.doc_lookup("预热", k=1)
    idx = c._DOC_INDEX
    pos = [r for r in load("cognition_calib.jsonl") if r.get("label") == 1]
    neg = [r for r in load("cognition_calib.jsonl") if r.get("label") == 0]
    neg += load("cognition_negatives.jsonl")

    # 归因：答案串在语料里存不存在
    flat = [(p, s.lower()) for p, s, _b in idx["sections"]]
    attr = {}
    for r in pos:
        found = any(any(e.lower() in s for e in r["expect"]) for _p, s in flat)
        attr[r.get("id") or r["query"]] = "has_answer" if found else "gap"
    gaps = [k for k, v in attr.items() if v == "gap"]

    out = {"corpus": {"sections": idx["tok_n"], "tokens": len(idx["tok_idf"])},
           "attr": attr, "gap": gaps, "runs": {}, "grid": []}

    for mode in ("bigram", "tok"):
        for rank in ("cover", "bm25"):
            os.environ["COGNITION_RECALL"] = mode
            os.environ["COGNITION_RANK"] = rank
            row = {f"hit@{k}": hit_of(pos, k) for k in (1, 3, 5, 8)}
            row["neg_hit"] = sum(1 for r in neg if c.doc_lookup(r["query"], k=3))
            out["runs"][f"{mode}/{rank}"] = row
            print(mode, rank, row)

    os.environ["COGNITION_RECALL"] = "tok"
    os.environ["COGNITION_RANK"] = "cover"
    for dm in (0.15, 0.20, 0.25, 0.30, 0.34):
        for rr in (0.55, 0.70, 0.85):
            os.environ["COGNITION_DOC_MIN_TOK"] = str(dm)
            os.environ["COGNITION_RARE_TOK"] = str(rr)
            cell = {"doc_min_tok": dm, "rare_ratio": rr, "hit@3": hit_of(pos, 3),
                    "neg_hit": sum(1 for r in neg if c.doc_lookup(r["query"], k=3))}
            out["grid"].append(cell)
            print(cell)
    os.environ.pop("COGNITION_DOC_MIN_TOK", None)
    os.environ.pop("COGNITION_RARE_TOK", None)

    out["default"] = {"recall_mode": c.RECALL_MODE, "rank_mode": c.RANK_MODE,
                      "doc_min_tok": c.DOC_MIN_TOK, "rare_ratio_tok": c.RARE_RATIO_TOK,
                      "pos": len(pos), "neg": len(neg)}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("gap:", gaps)
    print("written", OUT)


if __name__ == "__main__":
    main()
