# -*- coding: utf-8 -*-
"""R180 取证 2：图片相关的说法分流对不对（画面→vision，认字→OCR），以及真跑一次技能。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot, ai_local  # noqa: E402

IMG = os.getenv("IMG") or r"D:\wasily-work\ai-workbench\docs\screenshots\r179-b-panel.png"

CASES = [
    ("这张截图是什么界面", "image.see"),
    ("帮我看一下 fig.png 长什么样", "image.see"),
    ("读一下这张图里写了什么", "doc.read"),
    ("识别一下 a.png 里的文字", "doc.read"),
    ("这张图里的金额是多少", "doc.read"),
    ("今天几号", "time.now"),
]
print("== 分流 ==")
for q, want in CASES:
    calls = ai_copilot.plan(q)
    got = [c["tool"] for c in calls]
    print(f"{'OK ' if want in got else 'BAD'} {q!r:38} -> {got}  (want {want})")

print("\n== 真跑一次 image.see ==")
t0 = time.time()
r = ai_copilot.run_one(0, {"tool": "image.see", "args": {"path": IMG, "question": "这张截图是什么界面？"}})
print("ok:", r.get("ok"), "ms:", int((time.time() - t0) * 1000))
print("text:\n" + (r.get("text") or "")[:600])
print("\nvision_status:", ai_local.vision_status())

print("\n== 端到端：附件 + 问题 ==")
sid = ai_copilot.create_session("R180 看图自检")["id"]
msg = f"这张截图是什么界面？\n附件：r179-b-panel.png → {IMG}"
evs = list(ai_copilot.respond_events(sid, msg, deep=False, allow_tools=True))
tools = [e.get("tool") for e in evs if e.get("type") == "tool"]
print("events:", [e.get("type") for e in evs], "tools:", tools)
done = next((e for e in evs if e.get("type") == "done"), {})
print("reply:", str((done.get("reply") or {}).get("content") or "")[:400])
