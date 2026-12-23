# -*- coding: utf-8 -*-
"""R76：元认知校准的探针实验（论文 E1/E4 的最小实测）。

做什么：
1. 用 24 条人工构造的探针句（14 条域内 + 10 条域外）跑本机混合路由，得到置信度 s；
2. 对 s 做门槛扫描，输出「覆盖率 — 风险」曲线（元认知校准的核心指标）；
3. 对比两种检索策略在同一批句子上付出的检索次数：
   - 固定策略：永远检索（top-k RAG 的做法）        → 触发率 100%
   - 惊讶门控：只有 s < τ 才检索                    → 触发率 = 1 - coverage
4. 结果写 docs/r76-cognition-eval.json，供论文第 6 节引用。

诚实声明：n=24 是探针级样本，不是基准测试；数值只用于验证机制方向是否正确。
"""
from __future__ import annotations

import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 域内：期望能被路由到具体工具（"知道"是对的）
IN_DOMAIN = [
    ("把这段文字改成摘要放进 D:\\work\\a.md", "file.write"),
    ("读一下 D:\\work\\报价单.pdf", "doc.read"),
    ("看看 app\\main.py 这个文件", "file.read"),
    ("带我去 房间5 的 工位3", "room.route"),
    ("把 (0,0,0) 的东西抓到 (1,1,1)", "arm.pick"),
    ("仓库现在改了哪些文件", "git.status"),
    ("跑一下测试", "shell.run"),
    ("发布 100 120 这块瓦片的算力任务", "compute.publish"),
    ("算力板现在什么情况", "compute.board"),
    ("现在几点", "time.now"),
    ("列一下我的星球", "world.list"),
    ("在房间5钉一张工位", "bench.pin"),
    ("进这栋楼看看", "bldg.enter"),
    ("定位一下 我的图书馆", "world.locate"),
]

# 域外：没有工具能答，正确行为是「检索」或「承认不知道」，绝不是硬答
OUT_DOMAIN = [
    "光合作用为什么需要叶绿素",
    "解释一下卡尔曼滤波的直观含义",
    "唐朝一共有多少位皇帝",
    "海森堡不确定性原理说的是什么",
    "帮我写一首关于秋天的五言绝句",
    "为什么天空是蓝色的",
    "拿破仑哪一年加冕",
    "用一句话解释熵增",
    "地球上最深的海沟叫什么",
    "钢琴有多少个琴键",
]


def collect():
    from app import cognition, evolve
    rows = []
    for q, tool in IN_DOMAIN:
        r = evolve.hybrid_rank(q)
        raw = r[0]["score"] if r else 0.0
        s, gap, pred = cognition.evidence(q)
        rows.append({"q": q, "label": "in", "truth": tool, "score": s, "raw": raw,
                     "pred": pred, "ok": pred == tool})
    for q in OUT_DOMAIN:
        r = evolve.hybrid_rank(q)
        raw = r[0]["score"] if r else 0.0
        s, gap, pred = cognition.evidence(q)
        rows.append({"q": q, "label": "out", "truth": None, "score": s, "raw": raw,
                     "pred": pred, "ok": False})
    return rows


def sweep(rows, taus, key="score"):
    """覆盖率 = 被判定「知道」的比例；风险 = 被判定知道但答错的比例。

    key="score"     → 合流证据（R76 现行实现）
    key="raw"       → 单一余弦相似度（对照组：R76 探针里被证伪的那条路）
    """
    out = []
    for t in taus:
        covered = [r for r in rows if r[key] >= t]
        if not covered:
            out.append({"tau": t, "coverage": 0.0, "risk": 0.0, "trigger": 1.0,
                        "risk_in": 0.0, "wrong_out_passed": 0})
            continue
        wrong = [r for r in covered if not r["ok"]]
        out.append({
            "tau": t,
            "coverage": round(len(covered) / len(rows), 3),
            "risk": round(len(wrong) / len(covered), 3),
            "trigger": round(1 - len(covered) / len(rows), 3),
            "risk_in": round(sum(1 for r in covered if r["label"] == "in" and not r["ok"])
                             / max(1, sum(1 for r in covered if r["label"] == "in")), 3),
            "wrong_out_passed": sum(1 for r in covered if r["label"] == "out"),
            "tpr": round(sum(1 for r in covered if r["label"] == "in") / max(1, sum(1 for r in rows if r["label"] == "in")), 3),
            "tnr": round(sum(1 for r in rows if r["label"] == "out" and r[key] < t) / max(1, sum(1 for r in rows if r["label"] == "out")), 3),
        })
    return out


def main():
    rows = collect()
    s_in = [r["score"] for r in rows if r["label"] == "in"]
    s_out = [r["score"] for r in rows if r["label"] == "out"]
    taus = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]
    curve = sweep(rows, taus, "score")
    curve_raw = sweep(rows, taus, "raw")

    # 选点判据（论文 E4）：在覆盖率与风险之间取最大间隔（Youden 式），
    # 而不是"覆盖率固定后风险最低"——后者会把门槛推到 0.30，等于全答、风险 0.5。
    pick = max(curve, key=lambda c: c["tpr"] + c["tnr"])
    sep = (statistics.mean(s_in) - statistics.mean(s_out)) if s_in and s_out else 0.0
    raw_in = [r["raw"] for r in rows if r["label"] == "in"]
    raw_out = [r["raw"] for r in rows if r["label"] == "out"]
    rep = {
        "n": len(rows), "n_in": len(s_in), "n_out": len(s_out),
        "mean_score_in": round(statistics.mean(s_in), 3) if s_in else None,
        "mean_score_out": round(statistics.mean(s_out), 3) if s_out else None,
        "separation": round(sep, 3),
        "mean_raw_in": round(statistics.mean(raw_in), 3) if raw_in else None,
        "mean_raw_out": round(statistics.mean(raw_out), 3) if raw_out else None,
        "raw_separation": round((statistics.mean(raw_in) - statistics.mean(raw_out))
                                if raw_in and raw_out else 0.0, 3),
        "route_hit_rate_in": round(sum(1 for r in rows if r["label"] == "in" and r["ok"]) / len(IN_DOMAIN), 3),
        "curve": curve,
        "curve_raw_baseline": curve_raw,
        "picked_tau": pick["tau"],
        "at_picked": pick,
        "uniform_trigger_rate": 1.0,
        "gated_trigger_rate": pick["trigger"],
        "rows": rows,
    }
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "docs", "r76-cognition-eval.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)

    print(f"n={rep['n']} in={rep['n_in']} out={rep['n_out']}")
    print(f"evidence: mean in={rep['mean_score_in']} out={rep['mean_score_out']} sep={rep['separation']}")
    print(f"raw cos : mean in={rep['mean_raw_in']} out={rep['mean_raw_out']} sep={rep['raw_separation']}")
    print(f"route_hit_rate_in={rep['route_hit_rate_in']}")
    print(" tau  cov  risk  trig  out_pass | raw: cov  risk")
    for c, d in zip(curve, curve_raw):
        print(f" {c['tau']:.2f}  {c['coverage']:.2f}  {c['risk']:.2f}  {c['trigger']:.2f}   {c['wrong_out_passed']}"
              f"     | {d['coverage']:.2f}  {d['risk']:.2f}")
    print(f"picked tau={pick['tau']} coverage={pick['coverage']} risk={pick['risk']}")


if __name__ == "__main__":
    main()



