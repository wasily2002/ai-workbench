# -*- coding: utf-8 -*-
"""R180 取证 1：vision 角色真跑通（中文问 → 英文看图 → 中文答）。"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_kernel, ai_local  # noqa: E402

IMG = os.getenv("IMG") or r"D:\wasily-work\ai-workbench\docs\screenshots\r179-b-panel.png"

print("vision_status:", ai_local.vision_status())
print("role resolved:", bool(ai_kernel._role_model("vision")))

for q in ["这张截图里是什么界面？", "图里能看到哪些按钮？"]:
    t0 = time.time()
    r = ai_kernel.see_image(IMG, q)
    print(f"\nQ: {q}")
    print("  ok:", r.get("ok"), "| err:", r.get("error"))
    print("  en_question:", r.get("q_en"))
    print("  en_answer:", (r.get("en") or "")[:200])
    print("  zh_answer:", (r.get("zh") or "")[:200])
    print("  vision_ms:", r.get("ms"), "| total:", int((time.time() - t0) * 1000))

print("\nkeepalive:", ai_kernel._KEEP)
print("vision_status after:", ai_local.vision_status())
