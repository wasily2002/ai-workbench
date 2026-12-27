"""R148 取证：Rapier 真物理。

验的不是"能加载"，而是「引擎真的按行星重力在运动」：
  同一高度 2 m，地球 vs 火星各落一次，实测落地时间必须与 sqrt(2h/g) 对得上，
  且火星/地球的时间比 ≈ sqrt(g_earth/g_mars)。

跑法：.venv\\Scripts\\python.exe scripts\\r148_phy.py
成功标志：RESULT RAPIER-OK earth_err<=12% mars_err<=12% ratio 1.5~1.75
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.wb_shot import login, wb_session  # noqa: E402

INIT = "() => window.__wbPhy.init()"
TEST = "(k) => window.__wbPhy.test(k, 2.0)"
STAT = "() => JSON.stringify(window.__wbPhy.stat())"


def main() -> int:
    tag = "r148"
    with wb_session(width=1280, height=900, tag=tag) as s:
        tok = login()
        s.goto_world(tier="high", token=tok, land=True)
        # 引擎就绪（4.3 MB WASM 动态 import，首跑要给足时间）
        s.wait("() => window.__wbPhy && window.__wbPhy.stat().ready === true", 60000)
        st = json.loads(s.js(STAT))
        print("engine:", st.get("ver"), "g:", st.get("g"), "planet:", st.get("planet"))

        res = {}
        # 逐颗跑（每次都会重建 world，不能并行）
        for key in ("earth", "mars"):
            expr = """async (k) => { const o = await window.__wbPhy.test(k, 2.0); return JSON.stringify(o); }"""
            raw = s.page.evaluate(expr, key)
            d = json.loads(raw) if isinstance(raw, str) else raw
            res[key] = d
            print(f"[{key}] g={d['g']:.3f} drop={d['drop']:.3f} t={d['t']} theo={d['theo']:.4f} err={d['err']}")

        # 画面：走产品路径把一个箱体真的放下去（抽屉里的「放进世界」按钮 → spAddItem → phyDropItem）
        s.js("() => { const b = document.getElementById('btnScene'); const d = document.getElementById('sceneDrawer');"
             " if (b && d && !d.classList.contains('on')) b.click(); return 'ok'; }")
        s.wait("() => document.getElementById('sceneDrawer')?.classList.contains('on')", 8000)
        s.js("() => { const b = document.getElementById('itemAdd'); if (!b) return 'no-btn'; b.click(); return 'ok'; }")
        s.wait("() => { const st = window.__wbPhy.stat(); return st.dropped > 0; }", 45000)
        st2 = json.loads(s.js(STAT))
        print("after drop:", json.dumps(st2, ensure_ascii=False)[:400])
        s.shot("r148-item-dropped")
        # 刚体页：实测落地时间 vs 理论，一眼可比
        s.js("() => window.__wbPhys.render('rigid')")
        s.wait("() => { const ul = document.getElementById('physList'); return ul && ul.querySelectorAll('li').length > 3 && !/读取中/.test(ul.textContent); }", 20000)
        rows = s.js("""(() => { const ul = document.getElementById('physList');
            return [...ul.querySelectorAll('li')].map(li => [li.querySelector('span')?.textContent || '',
                                                            li.querySelector('b')?.textContent || '']); })()""")
        print("[rigid]")
        for k, v in rows:
            print(f"   - {k} = {v}")
        s.shot("r148-phys-rigid")
        # 物品近景（证明它真的躺在地上，不是浮着）
        du = s.js("""(() => { try { const b = window.__wbSpirit.itemPts(); if (!b.length) return null;
            const o = b[b.length - 1]; return window.__wbShotAt(o.x, o.y, o.z, 3.6, 800); }
            catch (e) { return 'ERR:' + e.message } })()""")
        if isinstance(du, str) and du.startswith("data:image"):
            import base64
            (Path("D:/wbshots") / f"{tag}-item-near.jpg").write_bytes(base64.b64decode(du.split(",", 1)[1]))
            print("item-near ->", f"{tag}-item-near.jpg")

        e, m = res.get("earth") or {}, res.get("mars") or {}
        ratio = (m.get("t") / e.get("t")) if (e.get("t") and m.get("t")) else None
        ok = (e.get("err") is not None and e["err"] <= 0.12
              and m.get("err") is not None and m["err"] <= 0.12
              and ratio is not None and 1.5 <= ratio <= 1.75)
        print("ratio mars/earth =", None if ratio is None else round(ratio, 3))
        print("RESULT", "RAPIER-OK" if ok else "RAPIER-FAIL",
              f"earth_err={None if e.get('err') is None else round(e['err']*100,1)}%",
              f"mars_err={None if m.get('err') is None else round(m['err']*100,1)}%",
              "ratio", None if ratio is None else round(ratio, 3))
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
