# -*- coding: utf-8 -*-
r"""R242 审计：逐个打开 hud 一级页，记录「能看到的正文首行」与 JS 报错 —— 用来回答
「这页是做什么的 / 是不是空白」。

输出一行一页：页名 | 可见正文长度 | 首 80 字 | 报错数
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8042"
PAGES = ["index", "universe", "universe3d", "planet", "games", "chain3d", "world", "group",
         "indoor", "micro", "model3d", "machining", "copilot", "entity", "evolve", "inbox",
         "crm", "plugins", "market", "control"]


def main():
    from wb_shot import wb_session
    with wb_session(width=1400, height=900, tag="r242") as s:
        for p in PAGES:
            errs = []
            s.page.on("pageerror", lambda e: errs.append(str(e)[:80]))
            try:
                s.page.goto(f"{BASE}/hud/{p}.html", wait_until="domcontentloaded", timeout=15000)
            except Exception as e:
                print(f"{p:12} GOTO-FAIL {str(e)[:60]}")
                continue
            s.page.wait_for_timeout(2200)
            st = s.page.evaluate("""() => {
              const skip = new Set(['hudNav', 'wbStatus', 'wbAuthBar']);
              let t = '';
              const walk = (el) => {
                for (const c of el.children) {
                  if (skip.has(c.id) || c.classList.contains('wbw') || c.tagName === 'SCRIPT'
                      || c.tagName === 'STYLE') continue;
                  if (c.children.length === 0) t += ' ' + (c.textContent || '');
                  else walk(c);
                }
              };
              walk(document.body);
              t = t.replace(/\\s+/g, ' ').trim();
              return {n: t.length, head: t.slice(0, 110),
                      btns: document.querySelectorAll('.wrap button, main button, .card button').length,
                      nav: !!document.getElementById('hudNav')};
            }""")
            print(f"{p:12} nav={int(st['nav'])} len={st['n']:5} | {st['head']}"
                  + (f"  !!ERR {errs[:1]}" if errs else ""))
            s.page.remove_listener("pageerror", lambda e: None) if False else None
            s.page.evaluate("() => 1")
    return 0


if __name__ == "__main__":
    sys.exit(main())
