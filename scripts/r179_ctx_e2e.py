# -*- coding: utf-8 -*-
"""R179 两项口径：
1) 上下文对比：旧固定提示（SYSTEM + 全部技能卡 + 4 条各 400 字历史） vs 新编译提示
2) 端到端：真对话里「仓库干净吗」是否真调到 git.status、「胡话」是否反问而不是乱动手
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_LOCAL_ENABLED", "1")

from app import ai_copilot, ai_kernel  # noqa: E402


def ctx_compare():
    msg = "还有哪些代码没提交"
    hist = [{"role": "user", "content": "把上周那份报价单找出来，客户是惠州精工五金，含税价按 11% 算"},
            {"role": "assistant", "content": "找到 3 份：QT-261227-001 / QT-261226-004 / QT-261220-002，最新一份合计 ¥11,006.2。"},
            {"role": "user", "content": "顺便看一下工作台里现在堆了多少东西，别把没用的都留着"},
            {"role": "assistant", "content": "工作台里共 128 个条目：文档 61、图片 34、代码 19、其他 14，占用 2.3 GB。"}]
    old = ai_copilot.SYSTEM
    for name, s in ai_copilot.SKILLS.items():
        old += f"\n- {name}({s.get('params') or ''}): {s.get('desc') or ''}"
    old += "\n\n历史：\n" + "\n".join(f"{h['role']}: {h['content'][:400]}" for h in hist[-4:])
    old += f"\n用户：{msg}"
    cards = [ai_kernel.card_of(p["tool"], ai_copilot.SKILLS.get(p["tool"]) or {})
             for p in ai_kernel.recall(msg, k=6) if p["tool"] in ai_copilot.SKILLS]
    msgs, rep = ai_kernel._router_messages(msg, cards, ai_kernel.active_shots())
    return {"old_tokens": ai_kernel.est_tokens(old), "new_tokens": rep["used"],
            "budget": rep["budget"], "kept": rep["kept"], "dropped": rep["dropped"],
            "cards": len(cards), "skills_total": len(ai_copilot.SKILLS)}


def e2e():
    out = []
    sid = ai_copilot.create_session("R179 自检")["id"]
    for msg in ["仓库干净吗", "这台机器今天表现怎么样啊哈哈"]:
        evs = list(ai_copilot.respond_events(sid, msg, deep=False, allow_tools=True))
        kinds = [e.get("type") for e in evs]
        tools = [e.get("tool") for e in evs if e.get("type") == "tool"] or \
                [c.get("tool") for e in evs if e.get("type") in ("plan",) for c in (e.get("calls") or [])]
        clarify = next((e.get("candidates") for e in evs if e.get("type") == "clarify"), None)
        done = next((e for e in evs if e.get("type") == "done"), {})
        reply = (done.get("reply") or {}).get("content") or (done.get("reply") or {}).get("text") or ""
        out.append({"q": msg, "kinds": kinds, "tools": tools,
                    "clarify": [c.get("tool") for c in clarify] if clarify else None,
                    "reply": str(reply)[:160]})
    return out


if __name__ == "__main__":
    import json
    print(json.dumps({"ctx": ctx_compare(), "e2e": e2e()}, ensure_ascii=False, indent=1))
