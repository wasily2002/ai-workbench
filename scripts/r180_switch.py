# -*- coding: utf-8 -*-
"""R180 取证 3：多模型复用的真实换载代价（1.5B ↔ 3B 连续切）。

R179 遗留问题：评测全落在同一模型上，keepalive.loads 一直是 0，等于「换载免费」这个假设没被验证过。
这里强制交替调用 router(1.5B) / writer(3B)，量出：首次加载、同模型连调、换载各花多久。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_kernel  # noqa: E402

MSG = [{"role": "user", "content": "仓库干净吗"}]
PLAN = [
    ("router", "冷启动 1.5B"),
    ("router", "同模型连调"),
    ("writer", "换到 3B"),
    ("router", "切回 1.5B"),
    ("writer", "再换 3B"),
]

rows = []
for role, note in PLAN:
    t0 = time.time()
    text, info = ai_kernel.call_role(role, MSG, max_tokens=24)
    total = int((time.time() - t0) * 1000)
    rows.append((role, note, info.get("model"), total, info.get("switched")))
    print(f"{role:7} {note:10} model={info.get('model')} total={total}ms switched={info.get('switched')} "
          f"out={ (text or '')[:40]!r}")

k = dict(ai_kernel._KEEP)
print("\nkeepalive:", k)
if k["loads"]:
    print(f"平均每次换载 {k['switch_ms'] // k['loads']} ms（含生成，不是纯加载时间）")
print("RESULT SWITCH-OK")
