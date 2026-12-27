# -*- coding: utf-8 -*-
"""R181 取证：缺参数必须在执行前问清楚（need 事件），填完才真跑。"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot  # noqa: E402

ok = True


def chk(label, cond, extra=""):
    global ok
    print(("  ✅ " if cond else "  ❌ ") + label + (f"  {extra}" if extra else ""))
    if not cond:
        ok = False


print("== 1) 参数规格表 ==")
rows = []
for t in sorted(ai_copilot.PARAM_SPEC):
    req = [f["key"] for f in ai_copilot.PARAM_SPEC[t] if f.get("required")]
    spec = ai_copilot.param_spec(t)
    rows.append((t, len(spec), len(req)))
    for f in spec:
        assert f.get("label") and f.get("kind") in ("text", "path", "textarea", "number"), (t, f)
print("  技能 / 字段数 / 必填数")
for t, n, r in rows:
    print(f"    {t:<14} {n}  {r}")

print("\n== 2) 缺参数判定（不跑证据，纯判定）==")
cases = [
    ("file.read", {}, ["path"]),
    ("file.read", {"path": "README.md"}, []),
    ("file.read", {"path": "   "}, ["path"]),
    ("file.write", {"path": "a.md"}, ["content"]),
    ("code.edit", {"path": "app/x.py"}, ["find", "replace"]),
    ("shell.run", {}, ["cmd"]),
    ("files.search", {"query": ""}, ["query"]),
    ("arm.pick", {"start": "0.35 0 0.02"}, ["goal"]),
    ("world.list", {}, []),
    ("git.status", {}, []),
    ("workspace.overview", {}, []),
]
for tool, args, want in cases:
    got = ai_copilot.missing_params(tool, args)
    chk(f"{tool} {json.dumps(args, ensure_ascii=False)} -> {got}", got == want, f"want {want}")

print("\n== 3) 反问候选自带「点了要填什么」==")
card = ai_copilot.clarify_card("files.search")
chk("files.search 候选 missing=['query']", card["missing"] == ["query"], json.dumps(card["missing"]))
chk("候选带 spec 字段", len(card["spec"]) == 1)
chk("候选带中文标签", bool(card["label"]), card["label"])
card2 = ai_copilot.clarify_card("workspace.overview")
chk("无必填技能的候选 missing 为空", card2["missing"] == [])

sid = ai_copilot.create_session("R181 缺参数自检")["id"]

print("\n== 4) force 一个缺参技能：必须出 need，且不许有 tool 事件 ==")
t0 = time.time()
evs = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                     force_calls=[{"tool": "code.edit", "args": {"path": "app/ai_copilot.py"}}]))
types = [e.get("type") for e in evs]
print("  events:", types, "ms:", int((time.time() - t0) * 1000))
chk("有 need 事件", "need" in types)
chk("没有 tool 事件（没空跑）", "tool" not in types)
need = next((e for e in evs if e.get("type") == "need"), {})
items = need.get("items") or []
chk("缺两项 find/replace", items and items[0]["missing"] == ["find", "replace"], json.dumps(items[:1], ensure_ascii=False))
done = next((e for e in evs if e.get("type") == "done"), {})
reply = str(((done.get("reply") or {}).get("content")) or "")
print("  回复:", reply[:160])
chk("回复点名要填什么", ("要替换的原文" in reply) and ("换成什么" in reply))

print("\n== 5) 填完再 force：这次必须真执行 ==")
evs2 = list(ai_copilot.respond_events(sid, "", allow_tools=True, force_calls=[{
    "tool": "file.read", "args": {"path": r"D:\wasily-work\ai-workbench\README.md"}}]))
t2 = [e.get("type") for e in evs2]
print("  events:", t2)
chk("有 tool 且成功", "tool" in t2 and any(e.get("ok") for e in evs2 if e.get("type") == "tool"))

print("\n== 6) 表单里那种一行文本坐标：arm.pick 要自己转成三个数 ==")
evs3 = list(ai_copilot.respond_events(sid, "", allow_tools=True, force_calls=[{
    "tool": "arm.pick", "args": {"start": "0.35 0 0.02", "goal": "0.15 0.25 0.02"}}]))
tool3 = next((e for e in evs3 if e.get("type") == "tool"), {})
print("  ok:", tool3.get("ok"), "| text:", str(tool3.get("text"))[:110])
chk("字符串坐标被接受并跑通", bool(tool3.get("ok")))

print("\n== 7) 不缺参数的技能不该被打断 ==")
evs4 = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                      force_calls=[{"tool": "workspace.overview", "args": {}}]))
t4 = [e.get("type") for e in evs4]
chk("无 need 事件", "need" not in t4, str(t4))
chk("直接出 tool", "tool" in t4)

print("\nRESULT " + ("NEED-OK" if ok else "NEED-FAIL"))
