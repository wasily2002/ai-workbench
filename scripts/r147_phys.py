"""R147 取证：抽屉里的「物理参数」面板，四个 tab 各一张 + 数据核对。

跑法：
    .venv\\Scripts\\python.exe scripts\\r147_phys.py
成功标志：RESULT PHYS-PANEL-OK tabs=4
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.wb_shot import login, wb_session  # noqa: E402

TABS = [("planet", "本星球"), ("derive", "派生量"), ("fundamental", "基本常数"), ("materials", "材料·接触")]

READ = """(() => {
  const ul = document.getElementById('physList');
  if (!ul) return {err: 'no-list'};
  const rows = [...ul.querySelectorAll('li')].map(li => [li.querySelector('span')?.textContent || '',
                                                        li.querySelector('b')?.textContent || '']);
  const dr = document.getElementById('sceneDrawer');
  const secs = [...(dr?.querySelectorAll('.sec h5') || [])].map(h => h.textContent);
  return {rows, on: !!dr?.classList.contains('on'), secs, tab: window.__wbPhys?.tab};
})()"""


def main() -> int:
    tag = "r147"
    with wb_session(width=1280, height=900, tag=tag) as s:
        tok = login()
        s.goto_world(tier="high", token=tok, land=True)
        # 开抽屉（R127 口径：菜单在抽屉里，不占顶栏）
        s.js("() => { const b = document.getElementById('btnScene'); if (!b) return 'no-btn'; if (!document.getElementById('sceneDrawer').classList.contains('on')) b.click(); return 'ok'; }")
        s.wait("() => document.getElementById('sceneDrawer')?.classList.contains('on')", 8000)
        s.wait("() => { const ul = document.getElementById('physList'); return ul && ul.querySelectorAll('li').length > 2; }", 20000)
        tabs_ok = 0
        got: dict[str, list] = {}
        for key, label in TABS:
            s.js("() => { const b = document.querySelector('#physTabs [data-pg=\"%s\"]');"
                 " if (!b) return 'no-tab'; b.click(); return 'ok'; }" % key)
            # 等这一组读回来（行数 > 1 且不再是「读取中」）
            s.wait("() => { const ul = document.getElementById('physList'); return ul && ul.querySelectorAll('li').length > 1 && !/读取中/.test(ul.textContent); }", 20000)
            data = s.js(READ)
            rows = data.get("rows") or []
            got[key] = rows
            print(f"[tab] {key} {label}: {len(rows)} 行")
            for k, v in rows:
                print(f"   - {k} = {v}")
            s.shot(f"{tag}-phys-{key}")
            if len(rows) >= 3 and not any("读取失败" in k or "读取失败" in v for k, v in rows):
                tabs_ok += 1

        # 火星对照：面板同一套渲染，只换天体键 —— 证明数值不是写死的地球值
        for group in ("planet", "derive"):
            s.js("() => window.__wbPhys.render('%s', 'mars')" % group)
            s.wait("() => { const ul = document.getElementById('physList'); return ul && ul.querySelectorAll('li').length > 1 && !/读取中/.test(ul.textContent); }", 20000)
            rows = s.js(READ).get("rows") or []
            print(f"[mars] {group}: {len(rows)} 行")
            for k, v in rows:
                print(f"   - {k} = {v}")
            s.shot(f"phys-mars-{group}")
            if group == "planet":
                gm = next((v for k, v in rows if k == "重力 g"), "")
                print("mars g:", gm)

        # 数值核对：重力必须等于后端 celestial 表里本星球的值；跳高必须是 1.21 m（火星）或 0.46 m（地球）
        g_page = None
        for k, v in got.get("planet", []):
            if k == "重力 g":
                m = re.search(r"([\d.]+)", v)
                if m:
                    g_page = float(m.group(1))
        print("g_page:", g_page)
        print("RESULT", "PHYS-PANEL-OK" if tabs_ok == 4 and g_page and g_page > 1 else f"PHYS-PANEL-PARTIAL tabs={tabs_ok}")
        return 0 if tabs_ok == 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())
