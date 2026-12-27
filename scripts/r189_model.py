# -*- coding: utf-8 -*-
"""R189 取证：建模内核接进副驾——一句话能路由到它、能出真实几何、能给出可打开的地址。"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import ai_copilot, model3d  # noqa: E402

ok, bad = [], []


def chk(name, cond, extra=""):
    (ok if cond else bad).append(name)
    print(("OK   " if cond else "FAIL ") + name + ((" | " + str(extra)) if extra else ""))


print("== 1. 板件：600×400×10 的铝板 + 四角孔 ==")
m1, r1 = model3d.compose("做一个 600×400×10 的铝板，四角各一个孔")
bb1 = model3d._bbox(m1["parts"])
print("  kind=%s name=%s parts=%d bb=%s" % (m1["kind"], m1["name"], len(m1["parts"]), bb1))
print("  reply:", r1[:90])
chk("识别成板件", m1["kind"] == "plate", m1["kind"])
chk("长度按毫米归一 = 0.6 m", abs(bb1["w"] - 0.6) < 0.02, bb1["w"])
chk("宽度 = 0.4 m", abs(bb1["d"] - 0.4) < 0.02, bb1["d"])
chk("板不高（没有立起来）", bb1["h"] < 0.03, bb1["h"])
chk("板 + 4 个孔位（孔口 + 倒角环）= 1 + 8 件", len(m1["parts"]) == 9, len(m1["parts"]))
chk("孔位是深色圆盘 4 枚", sum(1 for p in m1["parts"] if p["t"] == "cyl" and p["m"] == "rubber") == 4,
    [(p["t"], p["m"]) for p in m1["parts"][1:]])
chk("板坐在地面上（y 从 0 起）", abs(min(p["p"][1] for p in m1["parts"]
                                    if p["t"] == "box") - 0.005) < 0.006)

print("\n== 2. 型材框架：800×600×1200 ==")
m2, r2 = model3d.compose("做个 800×600×1200 的铝型材框架")
bb2 = model3d._bbox(m2["parts"])
print("  kind=%s parts=%d bb=%s" % (m2["kind"], len(m2["parts"]), bb2))
chk("识别成框架", m2["kind"] == "frame", m2["kind"])
chk("高 = 1.2 m", abs(bb2["h"] - 1.2) < 0.02, bb2["h"])
chk("截面按短边 5% = 0.03 m", abs(m2["params"]["prof"] - 0.03) < 1e-6, m2["params"].get("prof"))
chk("4 柱 + 8 横梁 = 12 件", len(m2["parts"]) == 12, len(m2["parts"]))

print("\n== 3. 老构件不能被新规则打破 ==")
m3, _ = model3d.compose("画一张 1.2 米长的原木餐桌")
bb3 = model3d._bbox(m3["parts"])
print("  kind=%s bb=%s" % (m3["kind"], bb3))
chk("仍是餐桌", m3["kind"] == "table", m3["kind"])
chk("1.2 米仍落在长度上", abs(bb3["w"] - 1.2) < 0.05 or abs(bb3["d"] - 1.2) < 0.05, bb3)
m4, _ = model3d.compose("做一个 0.8 米高的餐桌")
chk("餐桌高度 0.8", abs(model3d._bbox(m4["parts"])["h"] - 0.8) < 0.05,
    model3d._bbox(m4["parts"])["h"])

print("\n== 4. 确定性：同一句话两次结果一致 ==")
a, _ = model3d.compose("做一个 600×400×10 的铝板，四角各一个孔")
b, _ = model3d.compose("做一个 600×400×10 的铝板，四角各一个孔")
chk("两次 parts 完全相同", json.dumps(a["parts"], sort_keys=True) == json.dumps(b["parts"], sort_keys=True))

print("\n== 5. 路由：动作词 + 构件名才命中 ==")
cases = [("做个书架，1.8 米高", True), ("画一张 1.2 米的餐桌", True),
         ("做一个 600×400 的铝板", True), ("做个铝型材框架", True),
         ("做个总结", False), ("这个桌子的问题怎么修", False), ("看看文件", False),
         ("帮我把提到报价的文件找出来", False), ("跑一下测试", False)]
for text, want in cases:
    calls = ai_copilot.plan(text)
    got = [c["tool"] for c in calls]
    hit = "model.build" in got
    chk("「%s」→ %s" % (text, "建模" if want else "不建模"), hit == want, got)

print("\n== 5b. 走真实入口 plan_any（进化路由不能把它改道） ==")
for text in ("做一个 600×400×10 的铝板，四角各一个孔", "做个铝型材框架", "画一张 1.2 米的餐桌"):
    calls, src = ai_copilot.plan_any(text)
    got = [c["tool"] for c in calls]
    chk("plan_any「%s」→ model.build" % text, got[:1] == ["model.build"], "%s | %s" % (src, got))

print("\n== 6. 技能真的能跑通（含可打开地址） ==")
out = ai_copilot.SKILLS["model.build"]["run"]({"brief": "做一个 600×400×10 的铝板，四角各一个孔"})
print("  text:", (out.get("text") or "")[:90])
card = out.get("card") or {}
print("  card:", card.get("title"), "| url:", card.get("url"))
chk("返回 card.type=model", card.get("type") == "model", card.get("type"))
chk("带可打开的地址", (card.get("url") or "").startswith("/hud/model3d.html?prompt="), card.get("url"))
chk("外廓写进卡片", any("×" in i["v"] for i in (card.get("items") or [])),
    [i for i in (card.get("items") or [])])
out2 = ai_copilot.SKILLS["model.build"]["run"]({"brief": ""})
chk("空描述不硬建，先问一句", "告诉我做什么" in (out2.get("text") or ""), out2.get("text"))

print("\n== 7. 参数规格审计（新技能不能漏登记） ==")
audit = ai_copilot.spec_audit()
print("  audit:", json.dumps(audit, ensure_ascii=False)[:220])
chk("brief 已登记为必填", ai_copilot.param_spec("model.build")[0]["required"] is True,
    ai_copilot.param_spec("model.build"))
chk("审计无缺项", not (audit.get("missing") or audit.get("extra")), audit)

print("\n== RESULT ==")
print("PASS %d / FAIL %d" % (len(ok), len(bad)))
if bad:
    print("FAILED:", bad)
    print("RESULT R189-FAIL")
else:
    print("RESULT R189-OK")
