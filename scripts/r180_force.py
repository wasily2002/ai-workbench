# -*- coding: utf-8 -*-
"""R180 取证 4：反问候选被点中后能不能直接执行（force_calls）。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot  # noqa: E402

sid = ai_copilot.create_session("R180 反问自检")["id"]

print("== 1) 先说一句听不懂的话，看是否反问 ==")
evs = list(ai_copilot.respond_events(sid, "这台机器今天表现怎么样啊哈哈", allow_tools=True))
ev_clarify = next((e for e in evs if e.get("type") == "clarify"), None)
print("events:", [e.get("type") for e in evs])
print("candidates:", [c.get("tool") for c in (ev_clarify or {}).get("candidates", [])])

print("\n== 2) 点第一个候选：force 直接执行 ==")
cand = ((ev_clarify or {}).get("candidates") or [{}])[0]
if cand.get("tool"):
    t0 = time.time()
    evs2 = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                          force_calls=[{"tool": cand["tool"], "args": {}}]))
    print("events:", [e.get("type") for e in evs2])
    plan = next((e for e in evs2 if e.get("type") == "plan"), {})
    print("plan source:", plan.get("source"), "calls:", [c["tool"] for c in plan.get("calls") or []])
    done = next((e for e in evs2 if e.get("type") == "done"), {})
    print("ms:", int((time.time() - t0) * 1000))
    print("reply:", str(((done.get("reply") or {}).get("content")) or "")[:300])

print("\nRESULT FORCE-OK")
