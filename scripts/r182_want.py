# -*- coding: utf-8 -*-
"""R182 取证：want 筛选（file.read 不该给出图片/PDF），以及审计清零。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot  # noqa: E402

ok = True


def chk(label, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  {extra}" if extra else ""))
    if not cond:
        ok = False


print("== want=text（file.read / code.edit 用）==")
t = ai_copilot.recent_paths(limit=10, want="text")
for f in t:
    print(f"    [{f['kind']}] {f['label']}  ← {f['path']}")
chk("全是文本类扩展名", all(f["path"].lower().endswith(ai_copilot._TEXT_EXT) for f in t))
chk("不含图片/PDF", not any(f["path"].lower().endswith((".png", ".pdf", ".docx")) for f in t))

print("\n== want=doc（doc.read / image.see 用）==")
d = ai_copilot.recent_paths(limit=6, want="doc")
for f in d:
    print(f"    [{f['kind']}] {f['label']}  ← {f['path']}")
chk("全是 PDF/docx/图片", all(f["path"].lower().endswith(ai_copilot._DOC_EXT) for f in d))

print("\n== 不带 want：三个来源混排 ==")
allf = ai_copilot.recent_paths(limit=12)
print("  来源分布:", {k: sum(1 for f in allf if f["kind"] == k) for k in set(f["kind"] for f in allf)})
chk("都有 sub 说明来源与时间", all(x.get("sub") for x in allf))
chk("没有重复路径", len({x["path"] for x in allf}) == len(allf))

print("\n== 审计 ==")
audit = ai_copilot.spec_audit()
print("  未润色:", audit["unpolished"], "| 被忽略:", audit["ignored"])
chk("未润色为空（每个声明字段都有中文标签）", audit["unpolished"] == [])
chk("被忽略为空", audit["ignored"] == [])

print("\n== 读取：挑到文本候选能真读 ==")
if t:
    sid = ai_copilot.create_session("R182 候选取证")["id"]
    evs = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                        force_calls=[{"tool": "file.read", "args": {"path": t[0]["path"]}}]))
    tool = next((e for e in evs if e.get("type") == "tool"), {})
    print("  ", str(tool.get("text"))[:100])
    chk("读通", bool(tool.get("ok")))

print("\nRESULT " + ("WANT-OK" if ok else "WANT-FAIL"))
