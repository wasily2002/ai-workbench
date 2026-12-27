# -*- coding: utf-8 -*-
"""R190c 诊断：模型建好后说「再高一点」到底走到哪一步了。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

READ = """() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
  if (!a.length) return null; const o = a[a.length - 1];
  return { h: +(o.bb && o.bb.h || 0).toFixed(3), s: (o.xf && o.xf.s) || null,
           kind: o.kind, notes: (o.mdl && o.mdl.notes) || '', np: (o.parts || []).length }; }"""


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r190cd") as s:
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        print("parse('再高一点') =", s.js("() => JSON.stringify(__wbSpirit.parse('再高一点'))"))

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js("() => { const b = document.querySelector('#spiritFeed .plan .pbtn.primary'); if (b) b.click(); }")
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        print("建好:", s.js(READ))

        # 直接打后端，看 revise 是否真返回被放大的 xf.s
        j = s.js("""async () => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
          const o = a[a.length - 1];
          const r = await fetch('/api/model3d/compose', { method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ prompt: '再高一点', model: o.mdl }) });
          const jj = await r.json();
          return { ok: jj.ok, source: jj.source, reply: jj.reply, bb: jj.bb,
                   xf: jj.model && jj.model.xf, notes: jj.model && jj.model.notes, np: jj.model && (jj.model.parts||[]).length }; }""")
        print("后端 revise:", j)

        s.js("() => window.__wbSpirit.handle('再高一点')")
        for k in range(8):
            time.sleep(2.0)
            st = s.js("() => ({ state: __wbSpirit.state(), feed: (document.querySelector('#spiritFeed')||{}).innerText ? document.querySelector('#spiritFeed').innerText.slice(-240) : '' })")
            print("t=%2ds state=%s" % (k * 2 + 2, st.get("state")))
        print("改后:", s.js(READ))
        print("--- feed 尾部 ---")
        print(s.js("() => (document.querySelector('#spiritFeed')||{}).innerText || ''")[-400:] if False else "")
        print("RESULT R190C-DIAG-OK")
        return 0


if __name__ == "__main__":
    sys.exit(main())
