"""R89 实测：置信度校准（PAVA）在留出集上到底有没有用。

做法（先定判据，再跑；避免"跑完再挑指标"）：

  样本：`eval/datasets/cognition_calib.jsonl`（24 条域内 + 10 条域外），按 id 奇偶
        交错切成 dev / test 两半，**dev 拟合、test 只评一次**。
  标签：只有系统"作答"（state == know）时才算一次置信度声明——
        域内题：作答且命中期望关键词 → 1，否则 0（含"没命中却声称知道"）；
        域外题：作答 → 0（该说不知道却说知道），不作答 → 不计入声明。
  指标：ECE（10 箱）、覆盖率—风险曲线、覆盖率 70% 处风险、作答条数与命中率。
  判据：C1 ECE 相对下降 ≥ 30%；C2 覆盖率 70% 处风险不高于原始；C3 作答条数不增加
        （校准不许让它更敢乱答）；C4 单调性成立（表非降）。四条全过才建议启用。

用法：`python scripts/r89_calibration.py`
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

os.environ.setdefault("COGNITION_WEB", "0")
os.environ.setdefault("COGNITION_SEM", "0")

from app import calib, cognition  # noqa: E402

DATA = os.path.join(ROOT, "eval", "datasets", "cognition_calib.jsonl")
OUT = os.path.join(ROOT, "eval", "results", "r89-calibration.json")


def load():
    rows = []
    with open(DATA, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def split(rows):
    """奇偶交错切分：同一类样本（域内/域外）两边都有，避免一边全是负例。"""
    dev = [r for i, r in enumerate(rows) if i % 2 == 0]
    test = [r for i, r in enumerate(rows) if i % 2 == 1]
    return dev, test


def observe(row, mode: str = "router") -> dict:
    """跑一次认知判定（不写日志），返回分数与"是否命中"。"""
    out = cognition.judge(row["query"], save=False, allow_web=False, score_mode=mode)
    refs = " ".join((r.get("snippet") or "") + " " + (r.get("title") or "")
                    for r in out.get("refs") or [])
    expect = row.get("expect") or []
    hit = any(e.lower() in refs.lower() for e in expect) if expect else False
    # 只有"声称知道"才构成一次置信度声明
    claimed = out["state"] == cognition.KNOW
    ok = (1 if hit else 0) if row.get("label") == 1 else 0
    return {"id": row["id"], "label": row.get("label"), "state": out["state"],
            "score": out["score"], "score_raw": out.get("score_raw", out["score"]),
            "claimed": claimed, "hit": hit, "ok": ok,
            "unsupported": bool(out.get("unsupported")),
            "n_refs": len(out.get("refs") or []),
            "n_refs_hit": sum(1 for r in (out.get("refs") or [])
                              if any(e.lower() in ((r.get("snippet") or "") + (r.get("title") or "")).lower()
                                     for e in expect)) if expect else 0}


def to_pairs(obs):
    return [(o["score"], o["ok"]) for o in obs if o["claimed"]]


def summarize(obs, table=None) -> dict:
    claimed = [o for o in obs if o["claimed"]]
    pairs = [(o["score"], o["ok"]) for o in claimed]
    pos = [o for o in obs if o["label"] == 1]
    neg = [o for o in obs if o["label"] == 0]
    ev = calib.evaluate(pairs, table) if pairs else {"n": 0}
    return {
        "n": len(obs), "n_claimed": len(claimed),
        "claim_rate": round(len(claimed) / max(1, len(obs)), 3),
        "hit_rate_on_positives": round(sum(o["hit"] for o in pos) / max(1, len(pos)), 3),
        "false_claim_on_negatives": sum(1 for o in neg if o["claimed"]),
        "accuracy_of_claims": round(sum(o["ok"] for o in claimed) / max(1, len(claimed)), 3),
        "ece_raw": ev.get("ece_raw"), "ece_cal": ev.get("ece_cal"),
        "curve_raw": ev.get("curve_raw"), "curve_cal": ev.get("curve_cal"),
        "buckets": ev.get("buckets"),
    }


def experiment(rows, mode: str) -> dict:
    """一个口径下的完整实验：dev 拟合 → test 评估 → 四条判据。"""
    dev_rows, test_rows = split(rows)
    dev = [observe(r, mode) for r in dev_rows]
    test = [observe(r, mode) for r in test_rows]

    fit = calib.fit(to_pairs(dev))
    table = fit.get("table") if fit.get("ok") else None

    before = summarize(test)
    after = summarize(test, table)

    monotone = True
    if table:
        ys = [y for _, y in table]
        monotone = all(ys[i] <= ys[i + 1] + 1e-9 for i in range(len(ys) - 1))

    # 校准会改分数 → 三态判定跟着变，必须重新观测（不能只把分数换掉）
    if table:
        calib._save_state({**calib._load_state(), "enabled": True, "table": table})
        try:
            test_after = [observe(r, mode) for r in test_rows]
        finally:
            calib._save_state({**calib._load_state(), "enabled": False})
        after_live = summarize(test_after, table)
    else:
        test_after, after_live = test, after

    c1 = bool(before.get("ece_raw") and after.get("ece_cal") is not None
              and after["ece_cal"] <= 0.7 * before["ece_raw"])
    r0 = next((c["risk"] for c in (before.get("curve_raw") or []) if c["coverage"] == 0.7), None)
    r1 = next((c["risk"] for c in (after_live.get("curve_raw") or []) if c["coverage"] == 0.7), None)
    c2 = (r0 is not None and r1 is not None and r1 <= r0 + 1e-9)
    c3 = after_live["n_claimed"] <= before["n_claimed"]
    return {
        "mode": mode, "n_dev": len(dev), "n_test": len(test), "dev_pairs": len(to_pairs(dev)),
        "fit": {k: fit.get(k) for k in ("ok", "reason", "n", "levels", "ece_raw", "ece_cal")},
        "table": table, "before": before, "after_same_scores": after,
        "after_live": after_live,
        "risk70_before": r0, "risk70_after": r1,
        "checks": {"C1_ece_drop_30pct": c1, "C2_risk70_not_worse": c2,
                   "C3_not_more_claims": c3, "C4_monotone": monotone},
        "observations": {"dev": dev, "test": test_after},
    }


def main() -> int:
    rows = load()
    res = {m: experiment(rows, m) for m in ("router", "support")}
    for r in res.values():
        r["recommend_enable"] = bool(all(r["checks"].values()))

    # 口径对比：谁在"未校准"状态下的 ECE/风险@70% 更好，才是这轮真正的胜负
    a, b = res["router"], res["support"]
    cmp = {
        "ece_raw_router": a["before"].get("ece_raw"),
        "ece_raw_support": b["before"].get("ece_raw"),
        "risk70_router": a["before"].get("curve_raw") and next(
            (c["risk"] for c in a["before"]["curve_raw"] if c["coverage"] == 0.7), None),
        "risk70_support": b["before"].get("curve_raw") and next(
            (c["risk"] for c in b["before"]["curve_raw"] if c["coverage"] == 0.7), None),
        "claim_rate_router": a["before"].get("claim_rate"),
        "claim_rate_support": b["before"].get("claim_rate"),
        "accuracy_router": a["before"].get("accuracy_of_claims"),
        "accuracy_support": b["before"].get("accuracy_of_claims"),
    }
    out = {"round": "R89", "n_total": len(rows), "compare": cmp,
           "router": res["router"], "support": res["support"]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print("compare:", json.dumps(cmp, ensure_ascii=False, indent=2))
    for name, r in res.items():
        print(f"--- {name}: fit={r['fit']} table={r['table']}")
        print("   before:", json.dumps({k: r["before"][k] for k in
                                        ("n_claimed", "claim_rate", "accuracy_of_claims",
                                         "ece_raw", "hit_rate_on_positives")},
                                       ensure_ascii=False))
        print("   after :", json.dumps({k: r["after_live"][k] for k in
                                        ("n_claimed", "claim_rate", "accuracy_of_claims",
                                         "ece_cal")}, ensure_ascii=False))
        print("   checks:", r["checks"], "enable?", r["recommend_enable"])
    print("saved", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
