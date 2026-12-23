"""R81 评测：语料 persona 分层（产品 / 报告 / 论文）对检索的实际影响。

三个口径，同一批题、同一套阈值，只换「允许哪些 persona 参与」：

1. `flat`：不分层（R80 基线，报告与论文和产品文档同池竞争）；
2. `product-first`：默认行为——先只在 product 里找，一条都不中才回退到 report/paper；
3. `product-only`：绝对只在产品语料里找（最严格，用来量「研究记录贡献了多少召回」）。

负样本要求始终 0 命中：分层不是为了多回答，而是为了不再让报告冒充产品说明。
结果落 `eval/results/r81-persona-eval.json`。
"""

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


def run() -> int:
    os.environ["COGNITION_SEM"] = "0"          # 本轮只看词形层 + persona，语义层另有结论
    os.environ["COGNITION_WEB"] = "0"
    from app import cognition as cg

    cases = _cases()
    negs = _load("cognition_negatives.jsonl")
    res = {"cases": len(cases), "negatives": len(negs)}

    modes = {
        "flat": ("product", "report", "paper"),
        "product_only": ("product",),
        "product_first": None,                  # None = doc_lookup 默认（回退）
    }
    for name, personas in modes.items():
        hit, lat, persona_of_hit, fallback = 0, [], {}, 0
        detail = []
        for c in cases:
            t0 = time.time()
            hs = cg.doc_lookup(c["query"], k=1, personas=personas)
            lat.append((time.time() - t0) * 1000)
            top = hs[0] if hs else None
            ok = bool(top) and _hit(top["snippet"], c["expect"])
            hit += ok
            if top:
                p = top.get("persona", "?")
                persona_of_hit[p] = persona_of_hit.get(p, 0) + 1
                if p != "product":
                    fallback += 1
            detail.append({"id": c["id"], "hit": ok,
                           "persona": (top or {}).get("persona"),
                           "score": (top or {}).get("score"),
                           "title": (top or {}).get("title")})
        neg_hits = sum(1 for n in negs if cg.doc_lookup(n["query"], k=1, personas=personas))
        row = {"hit@1": hit, "total": len(cases), "neg_hits": neg_hits,
               "p50_ms": round(statistics.median(lat), 1),
               "persona_of_top1": persona_of_hit, "archive_top1": fallback,
               "detail": detail}
        res[name] = row
        print(f"{name:14s} hit@1={hit}/{len(cases)}  负样本={neg_hits}/{len(negs)}  "
              f"p50={row['p50_ms']} ms  top1 来源={persona_of_hit}")

    # persona 分布本身也是产品事实：语料里到底有多少是研究记录
    secs = cg._corpus()
    dist = {}
    for p, _t, _sb in secs:
        k = cg.persona_of(p)
        dist[k] = dist.get(k, 0) + 1
    res["corpus_persona"] = dist
    print("语料分段 persona 分布：", dist)

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "r81-persona-eval.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("写入", os.path.join(OUT, "r81-persona-eval.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
