# -*- coding: utf-8 -*-
"""R179 内核实测：召回覆盖率 → 模型路由命中率 → 迭代一轮。
"""
import json
import os
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
os.environ.setdefault("AI_LOCAL_ENABLED", "1")
OUT = os.path.join(os.getenv("WB_SHOT_DIR") or r"D:\wbshots", "r179_kernel.json")

from app import ai_kernel  # noqa: E402

CASES = [
    ("工作台里现在堆了多少东西", "workspace.overview"),
    ("几点了", "time.now"),
    ("今天几号", "time.now"),
    ("有哪些世界", "world.list"),
    ("库里都存了哪些星球", "world.list"),
    ("22.54 114.06 这个点在世界的哪个位置", "world.locate"),
    ("帮我把提到报价的文件找出来", "files.search"),
    ("搜一下 mat-ledger 相关的内容", "files.search"),
    ("还有哪些代码没提交", "git.status"),
    ("仓库干净吗", "git.status"),
    ("跑一下测试", "shell.run"),
    ("把 app/main.py 里的 8010 换成 8013", "code.edit"),
    ("带我去 3 层 302", "room.route"),
    ("302 房间怎么走", "room.route"),
    ("这楼一共几个房间", "room.list"),
    ("进 main:17 那栋楼", "bldg.enter"),
    ("积分池里还剩多少", "compute.stats"),
    ("待领的任务有哪些", "compute.board"),
    ("在 302 钉个工位", "bench.pin"),
    ("这栋楼有多少户", "room.list"),
]
ai_kernel.seed_cases([(q, t, "R179 金标") for q, t in CASES])
print("cases:", len(ai_kernel.cases_list()))

print("\n== A. 纯规则+召回（不动模型）")
rows = []
hit = 0
for q, want in CASES:
    r = ai_kernel.route(q, allow_model=False)
    got = [c["tool"] for c in r["calls"]]
    top = [x["tool"] for x in ai_kernel.recall(q, k=6)]
    ok = want in got
    inc = want in top
    hit += ok
    rows.append({"q": q, "want": want, "got": got, "recall_hit": inc, "src": r["source"]})
    print(f"{'HIT ' if ok else ('WRONG' if got else 'MISS ')} rec={'Y' if inc else 'n'} | {q[:24]:24} | "
          f"want={want:18} | got={','.join(got) or '-':20} | top3={','.join(top[:3])}")
print(f"规则命中 {hit}/{len(CASES)} = {hit / len(CASES):.0%}；召回覆盖 {sum(1 for x in rows if x['recall_hit'])}/{len(CASES)}")

print("\n== B. 带模型路由（router 1.5B，置信低才升级 3B）")
h2 = w2 = m2 = 0
rows2 = []
for q, want in CASES:
    r = ai_kernel.route(q)
    got = [c["tool"] for c in r["calls"]]
    if want in got:
        h2 += 1; tag = "HIT "
    elif got:
        w2 += 1; tag = "WRONG"
    else:
        m2 += 1; tag = "MISS "
    rows2.append({"q": q, "want": want, "got": got, "src": r["source"], "conf": r["conf"],
                  "ms": r["ms"], "clarify": [c["tool"] for c in r.get("clarify") or []]})
    print(f"{tag} | {q[:24]:24} | want={want:18} | got={','.join(got) or '-':20} | "
          f"{r['source']:14} conf={r['conf']} {r['ms']}ms")
print(f"模型路由命中 {h2}/{len(CASES)} = {h2 / len(CASES):.0%} | 错 {w2} | 空 {m2}")

st = ai_kernel.status()
print("\n== 内核状态")
print("resident:", st["resident"])
print("keepalive:", st["keepalive"])
print("budget:", st["budget"])
print("roles:", {k: v["resolved"] for k, v in st["roles"].items()})

json.dump({"rule": rows, "model": rows2, "status": st},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\nwrote", OUT)
