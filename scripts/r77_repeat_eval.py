# -*- coding: utf-8 -*-
"""R77：重复提问的检索衰减实验（论文 E1 的"触发率随巩固下降"）。

问题：同一批问题问两轮，第二轮还需要去查吗？
如果双速记忆的在线通道成立，第一轮查得的答案写进签名快记忆后，
第二轮应当直接从记忆作答（state=know, from_memory=True），检索触发率 Δ 下降。

装置：8 条关于本工作台自身资料的问题（docs/ 下确有内容），本地离线跑（COGNITION_WEB=0）。
输出：docs/r77-repeat-eval.json
"""
from __future__ import annotations

import json
import os
import sys

os.environ.setdefault("COGNITION_WEB", "0")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_questions(name: str = "cognition_repeat.jsonl") -> list[str]:
    """题目只从 eval/datasets 读：那里不在检索语料里，避免「问题自己被当答案」。

    这条约束是 R79 加的：早先把题面写进 docs/ 的报告里，结果域外问题也能被
    「检索到」——字面重合 1.0，任何字面方法都会命中。见 tests/test_r79_eval_isolation.py。
    """
    path = os.path.join(ROOT, "eval", "datasets", name)
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line)["query"])
    return out


QUESTIONS = load_questions()


def run_round(cg, rnd: int):
    rows = []
    for q in QUESTIONS:
        r = cg.judge(q, allow_web=False)
        rows.append({"q": q, "state": r["state"], "score": r["score"],
                     "looked_up": r["looked_up"], "from_memory": r["from_memory"],
                     "tiers": r["tiers"], "refs": len(r["refs"])})
    return rows


def summarise(rows):
    n = len(rows) or 1
    return {
        "n": len(rows),
        "trigger_rate": round(sum(1 for r in rows if r["looked_up"]) / n, 3),
        "know_rate": round(sum(1 for r in rows if r["state"] == "know") / n, 3),
        "from_memory": round(sum(1 for r in rows if r["from_memory"]) / n, 3),
        "with_source": round(sum(1 for r in rows if r["refs"] > 0) / n, 3),
    }


def run_isolated(cg, tmpdir: str):
    """每个问题一条独立的新库：排除「同批问题互相污染」，这才是干净的第一次/第二次对比。"""
    rows = []
    for i, q in enumerate(QUESTIONS):
        db = os.path.join(tmpdir, f"cg-iso-{i}.db")
        if os.path.exists(db):
            os.remove(db)
        os.environ["COGNITION_DB"] = db
        a = cg.judge(q, allow_web=False)
        b = cg.judge(q, allow_web=False)
        rows.append({"q": q,
                     "r1": {"state": a["state"], "score": a["score"], "looked_up": a["looked_up"],
                            "from_memory": a["from_memory"], "tiers": a["tiers"], "refs": len(a["refs"])},
                     "r2": {"state": b["state"], "score": b["score"], "looked_up": b["looked_up"],
                            "from_memory": b["from_memory"], "tiers": b["tiers"], "refs": len(b["refs"])}})
    return rows


NEGATIVES = load_questions("cognition_negatives.jsonl")


def run_negatives(cg, tmpdir: str):
    """负样本：本机资料里根本没有的东西，绝不能查出一段不相干的文来冒充知道。"""
    rows = []
    for i, q in enumerate(NEGATIVES):
        db = os.path.join(tmpdir, f"cg-neg-{i}.db")
        if os.path.exists(db):
            os.remove(db)
        os.environ["COGNITION_DB"] = db
        r = cg.judge(q, allow_web=False)
        rows.append({"q": q, "state": r["state"], "score": r["score"],
                     "looked_up": r["looked_up"], "tiers": r["tiers"],
                     "refs": [x["title"] for x in r["refs"]]})
    return rows


def main():
    from app import cognition as cg
    isolated = "--isolated" in sys.argv
    negatives = "--negatives" in sys.argv
    if negatives:
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="cg-r77-neg-")
        rows = run_negatives(cg, tmpdir)
        rep = {"mode": "negatives", "n": len(NEGATIVES), "rows": rows,
               "note": "本机无互联网、docs/ 里也没有这些内容；允许 lookup 但 refs 必须为空或不相关。"}
        os.makedirs(os.path.join(ROOT, "eval", "results"), exist_ok=True)
        out = os.path.join(ROOT, "eval", "results", "r77-negative-eval.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        for r in rows:
            print(f"  {r['state']:8s} score={r['score']:<5} lookup={r['looked_up']} tiers={r['tiers']} refs={r['refs']}  {r['q']}")
        return
    if isolated:
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="cg-r77-iso-")
        rows = run_isolated(cg, tmpdir)
        s1 = summarise([dict(r["r1"], state=r["r1"]["state"]) for r in rows])
        s2 = summarise([dict(r["r2"], state=r["r2"]["state"]) for r in rows])
        rep = {
            "mode": "isolated", "n_questions": len(QUESTIONS),
            "round1": s1, "round2": s2,
            "delta_trigger": round(s1["trigger_rate"] - s2["trigger_rate"], 3),
            "delta_know": round(s2["know_rate"] - s1["know_rate"], 3),
            "rows": rows,
            "note": "每条问题各自一个新库（互不污染）；离线，二级检索为 docs/ 资料。",
        }
        os.makedirs(os.path.join(ROOT, "eval", "results"), exist_ok=True)
        out = os.path.join(ROOT, "eval", "results", "r77-repeat-eval-isolated.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        print(f"n={len(QUESTIONS)} (isolated)")
        print(f"R1 trigger={s1['trigger_rate']} know={s1['know_rate']} src={s1['with_source']}")
        print(f"R2 trigger={s2['trigger_rate']} know={s2['know_rate']} from_mem={s2['from_memory']} src={s2['with_source']}")
        print(f"Δtrigger={rep['delta_trigger']} Δknow={rep['delta_know']}")
        for r in rows:
            print(f"  {r['r1']['state']:6s}->{r['r2']['state']:6s} {r['r1']['tiers']}->{r['r2']['tiers']}  {r['q']}")
        return

    r1 = run_round(cg, 1)
    s1 = summarise(r1)
    r2 = run_round(cg, 2)
    s2 = summarise(r2)
    rep = {
        "n_questions": len(QUESTIONS),
        "round1": s1, "round2": s2,
        "delta_trigger": round(s1["trigger_rate"] - s2["trigger_rate"], 3),
        "delta_know": round(s2["know_rate"] - s1["know_rate"], 3),
        "rows_round1": r1, "rows_round2": r2,
        "note": "本地离线（无联网），二级检索为 docs/ 资料；第二轮命中来自第一轮写入的签名快记忆。",
    }
    os.makedirs(os.path.join(ROOT, "eval", "results"), exist_ok=True)
    out = os.path.join(ROOT, "eval", "results", "r77-repeat-eval.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)

    print(f"n={len(QUESTIONS)}")
    print(f"R1 trigger={s1['trigger_rate']} know={s1['know_rate']} from_mem={s1['from_memory']} src={s1['with_source']}")
    print(f"R2 trigger={s2['trigger_rate']} know={s2['know_rate']} from_mem={s2['from_memory']} src={s2['with_source']}")
    print(f"Δtrigger={rep['delta_trigger']} Δknow={rep['delta_know']}")
    for a, b in zip(r1, r2):
        print(f"  {a['state']:6s}->{b['state']:6s} {a['tiers']}->{b['tiers']}  {a['q']}")


if __name__ == "__main__":
    main()
