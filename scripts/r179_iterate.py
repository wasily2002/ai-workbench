# -*- coding: utf-8 -*-
"""R179 迭代一轮：离线口径（无模型）80% → 蒸馏后应上升。"""
import json
import os
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_kernel  # noqa: E402

print("active_shots:", len(ai_kernel.active_shots()), "| hints:", len(ai_kernel.kw_hints()))
r = ai_kernel.iterate(allow_model=True, max_new=8)
print(json.dumps({k: v for k, v in r.items() if k != "fails"}, ensure_ascii=False, indent=1))
print("fails:", json.dumps(r["fails"], ensure_ascii=False))
print("\nversions:")
for v in ai_kernel.versions():
    print(" ", {k: v[k] for k in ("id", "kind", "score", "hit", "total", "active", "note")})
print("\nnow hints:", ai_kernel.kw_hints())

# 再评测一次，确认线上口径（读 DB 里的 active 版本）确实变好
ev = ai_kernel._evaluate(ai_kernel.active_shots(), allow_model=False)
print("\n线上 rule 口径:", ev["score"], f"{ev['hit']}/{ev['total']}", "错", ev["wrong"])
for d in ev["detail"]:
    if d["tag"] != "hit":
        print("  未中:", d["q"], "want", d["want"], "got", d["got"])
