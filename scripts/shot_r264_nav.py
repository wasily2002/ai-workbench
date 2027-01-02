# -*- coding: utf-8 -*-
"""R264 取证：左侧导航分组标题（世界）与菜单项（我的星球）的真实计算字号对比。"""
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench\scripts")
from wb_shot import wb_session, BASE  # noqa: E402

MEASURE = """() => {
  const out = {groups: [], items: []};
  document.querySelectorAll('#hudNav .morebox>b').forEach(b => {
    const cs = getComputedStyle(b);
    out.groups.push({t: b.textContent.trim(), px: cs.fontSize, w: cs.fontWeight, c: cs.color,
                     h: Math.round(b.getBoundingClientRect().height)});
  });
  document.querySelectorAll('#hudNav .morebox a').forEach(a => {
    const cs = getComputedStyle(a);
    out.items.push({t: a.textContent.trim(), px: cs.fontSize, c: cs.color});
  });
  return out;
}"""

with wb_session(width=1440, height=900, tag="r264") as s:
    page = s.page
    page.goto(BASE + "/hud/home.html")
    page.wait_for_timeout(3500)
    m = page.evaluate(MEASURE)
    print("分组标题：", m["groups"])
    print("菜单项：", m["items"][:6])
    # 明确核对「世界」比「我的星球」大
    world = next((g for g in m["groups"] if g["t"] == "世界"), None)
    planet = next((i for i in m["items"] if i["t"] == "我的星球"), None)
    if world and planet:
        ok = float(world["px"][:-2]) > float(planet["px"][:-2])
        print(f"核对：世界 {world['px']} vs 我的星球 {planet['px']} -> {'OK 更大' if ok else 'FAIL 没更大'}")
    else:
        print("核对：没找到两个节点", world, planet)
    s.shot("a-nav")
    print("已截图")
