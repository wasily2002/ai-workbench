# -*- coding: utf-8 -*-
"""R179 基线：现有「规则 + 进化路由」在自然表述上的命中率。

命中 = 期望工具出现在 calls 里；错命中 = calls 非空但没有期望工具（比空更糟，
用户会看到一段看似认真、其实答非所问的结果）。
"""
import json
import os
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot  # noqa: E402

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

hit = wrong = miss = 0
rows = []
for q, want in CASES:
    try:
        calls, src = ai_copilot.plan_any(q)
    except Exception as e:
        calls, src = [], f"error:{e}"
    tools = [c["tool"] for c in calls]
    if want in tools:
        hit += 1
        tag = "HIT "
    elif tools:
        wrong += 1
        tag = "WRONG"
    else:
        miss += 1
        tag = "MISS"
    rows.append({"q": q, "want": want, "got": tools, "src": src, "tag": tag})

for r in rows:
    print(f"{r['tag']:5} | {r['q'][:26]:26} | want={r['want']:20} | got={','.join(r['got']) or '-':34} | {r['src']}")
n = len(CASES)
print(f"\n命中 {hit}/{n} = {hit / n:.0%} | 错命中 {wrong} | 空 {miss}")
json.dump({"n": n, "hit": hit, "wrong": wrong, "miss": miss, "rows": rows},
          open(os.path.join(os.getenv("WB_SHOT_DIR") or r"D:\wbshots", "r179_baseline.json"), "w",
               encoding="utf-8"), ensure_ascii=False, indent=1)
