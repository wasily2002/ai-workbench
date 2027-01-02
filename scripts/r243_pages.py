"""R243：把工作台每个功能页面的真实文案/按钮/输入抓出来，写使用手册用（不靠猜）。

  $env:PYTHONPATH='D:\\wasily-work\\ai-workbench'; $env:WB_SHOT_DIR='D:\\wbshots'
  .venv\\Scripts\\python.exe scripts\\r243_pages.py 8051
"""
import json
import sys

from wb_shot import wb_session

PORT = sys.argv[1] if len(sys.argv) > 1 else "8051"
BASE = f"http://127.0.0.1:{PORT}"
PAGES = ["home", "universe3d", "planet", "games", "chain3d", "world", "group", "indoor",
         "model3d", "copilot", "evolve", "inbox", "market", "plugins", "control", "mail",
         "files", "settings"]

JS = """(() => {
  const clean = t => (t || '').replace(/\\s+/g, ' ').trim();
  const heads = [...document.querySelectorAll('h1,h2,h3')].map(e => clean(e.textContent)).filter(Boolean).slice(0, 14);
  const btns = [...document.querySelectorAll('button,a.btn,[role=button]')]
      .map(e => clean(e.textContent)).filter(t => t && t.length < 24);
  const ins = [...document.querySelectorAll('input,textarea,select')]
      .map(e => clean(e.getAttribute('placeholder') || e.getAttribute('aria-label') || '')).filter(Boolean);
  return {title: document.title, heads,
          btns: [...new Set(btns)].slice(0, 26),
          ins: [...new Set(ins)].slice(0, 10),
          text: clean(document.body.innerText).slice(0, 320)};
})()"""

out = {}
with wb_session(width=1500, height=960, tag="r243") as s:
    for p in PAGES:
        try:
            s.page.goto(f"{BASE}/hud/{p}.html", wait_until="domcontentloaded")
            s.page.wait_for_timeout(1800)
            out[p] = s.js(JS)
            print("==", p, out[p].get("title"))
            print("  H:", " | ".join(out[p].get("heads", [])[:8]))
            print("  B:", " | ".join(out[p].get("btns", [])[:18]))
            print("  I:", " | ".join(out[p].get("ins", [])[:6]))
        except Exception as e:
            print("==", p, "ERR", e)

with open(r"D:\wbshots\r243_pages.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("saved D:\\wbshots\\r243_pages.json")
