# -*- coding: utf-8 -*-
"""R182 取证：①规格由声明串驱动（新技能漏登记不再漏表单）②路径字段的「最近」候选。"""
import json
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


print("== 1) 声明串解析 ==")
for s, want_keys, want_req in [
    ("", [], []),
    ("path", ["path"], ["path"]),
    ("path?, question?", ["path", "question"], []),
    ("path, content", ["path", "content"], ["path", "content"]),
    ("start[3], goal[3]", ["start", "goal"], ["start", "goal"]),
    ("room, floor?", ["room", "floor"], ["room"]),
]:
    got = ai_copilot.derive_spec(s)
    keys = [f["key"] for f in got]
    req = [f["key"] for f in got if f["required"]]
    chk(f'"{s}" -> {keys} 必填 {req}', keys == want_keys and req == want_req)

print("\n== 2) 必填性以声明串为准（手写层改不动）==")
doc_spec = ai_copilot.param_spec("doc.read")
chk("doc.read 声明 path? → 生效必填=False",
    doc_spec and doc_spec[0]["required"] is False, json.dumps(doc_spec[:1], ensure_ascii=False))
chk("doc.read 空参数不再被拦", ai_copilot.missing_params("doc.read", {}) == [])
chk("file.read 仍是必填", ai_copilot.missing_params("file.read", {}) == ["path"])

print("\n== 3) 新技能只要写 params 就自动有表单（不再依赖手写登记）==")
fake = "__r182_probe"
ai_copilot.SKILLS[fake] = {"name": fake, "desc": "探针技能：验证自动规格", "params": "path, note?, axis[3]",
                           "icon": "◇", "side_effect": False, "run": lambda a: {"text": "", "card": None}}
try:
    spec = ai_copilot.param_spec(fake)
    print("  自动规格:", json.dumps(spec, ensure_ascii=False))
    chk("字段 3 个", len(spec) == 3)
    chk("必填 = path/axis", [f["key"] for f in spec if f["required"]] == ["path", "axis"])
    chk("path 自动识别为路径控件", spec[0]["kind"] == "path")
    chk("未润色字段仍有中文标签", spec[1]["label"] == "note" or spec[1]["label"] != "")
    chk("数组字段带 arity 与提示", spec[2].get("arity") == 3 and "3 个数" in (spec[2].get("ph") or ""))
    chk("缺项判定自动生效", ai_copilot.missing_params(fake, {"path": "a", "axis": "1 2 3"}) == [])
    nf = ai_copilot.need_items([{"tool": fake, "args": {"path": "a"}}])
    chk("need_items 能识别缺 axis", nf and nf[0]["missing"] == ["axis"])
finally:
    ai_copilot.SKILLS.pop(fake, None)

print("\n== 4) 规格审计 ==")
audit = ai_copilot.spec_audit()
print("  技能数:", audit["skills"], "有参数:", audit["with_params"])
print("  未润色:", json.dumps(audit["unpolished"], ensure_ascii=False))
print("  被忽略的手写项:", json.dumps(audit["ignored"], ensure_ascii=False))
chk("没有「手写却被声明串丢弃」的字段", audit["ignored"] == [])

print("\n== 5) 最近的路径候选（只列真实存在的）==")
files = ai_copilot.recent_paths(limit=12)
for f in files[:6]:
    print(f"    [{f['kind']}] {f['label']}  ← {f['sub']}")
chk("有候选", len(files) > 0, f"共 {len(files)} 个")
chk("全部真实存在", all(os.path.exists(f["path"]) for f in files))
chk("路径是绝对路径", all(os.path.isabs(f["path"]) for f in files))
print("  按关键词过滤 q=ai_copilot:", len(ai_copilot.recent_paths(limit=12, q="ai_copilot")))

print("\n== 6) 端到端：缺 path 时 need 的字段必须是路径控件（前端才知道给「最近」按钮）==")
sid = ai_copilot.create_session("R182 规格自检")["id"]
evs = list(ai_copilot.respond_events(sid, "看看文件", allow_tools=True))
types = [e.get("type") for e in evs]
print("  events:", types)
chk("读文件被当成明确指令、直接进 need", "need" in types, str(types))
need = next((e for e in evs if e.get("type") == "need"), {})
it = (need.get("items") or [{}])[0]
print("  缺参数项:", it.get("label"), it.get("missing"))
chk("缺 path", it.get("missing") == ["path"])
chk("path 是路径控件", any(f["key"] == "path" and f["kind"] == "path" for f in it.get("spec") or []))

print("\n== 7) 用候选填上再执行，必须真读到 ==")
pick = ai_copilot.recent_paths(limit=1)
if pick:
    evs2 = list(ai_copilot.respond_events(sid, "", allow_tools=True,
                                         force_calls=[{"tool": "file.read", "args": {"path": pick[0]["path"]}}]))
    t2 = [e.get("type") for e in evs2]
    tool = next((e for e in evs2 if e.get("type") == "tool"), {})
    print("  events:", t2, "| ok:", tool.get("ok"), "|", str(tool.get("text"))[:80])
    chk("从候选挑路径能读通", "tool" in t2 and bool(tool.get("ok")))
else:
    chk("有候选可测", False, "recent_paths 为空")

print("\nRESULT " + ("SPEC-OK" if ok else "SPEC-FAIL"))
