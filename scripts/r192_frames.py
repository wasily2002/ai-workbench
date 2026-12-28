# -*- coding: utf-8 -*-
"""R192 取证帧：树（4 层冠）/ 咖啡座一组 / 思考窗，都从对话区扒真渲染帧。

为什么另写一个：整页截图是第三人称夜景街景，6 米的树和 7 件咖啡座缩在画面里认不出来。
精灵每步的结果帧是相机对着那件东西拍的，那才是"这棵树长什么样"的证据。
"""
from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import login, wb_session  # noqa: E402

OUT = Path(r"D:\wbshots")
CLICK_OK = """() => { const cs = document.querySelectorAll('#spiritFeed .plan');
  const c = cs[cs.length - 1]; if (!c) return false;
  const b = c.querySelector('.pbtn.primary'); if (!b) return false; b.click(); return true; }"""
LAST_IMG = """() => { const im = document.querySelectorAll('#spiritFeed img');
  if (!im.length) return ''; const s = im[im.length - 1].src || '';
  return s.slice(0, 5) === 'data:' ? s : ''; }"""
NPLAN = "() => document.querySelectorAll('#spiritFeed .plan').length"


def dump(s, name: str) -> int:
    uri = s.js(LAST_IMG)
    if not uri:
        print("  !! 没有 dataURL 的图:", name)
        return 0
    raw = base64.b64decode(uri.split(",", 1)[1])
    p = OUT / name
    p.write_bytes(raw)
    print("  [frame] %s %d bytes" % (p.name, len(raw)))
    return 1


def ask(s, text, wait_ms=150000):
    n0 = s.js(NPLAN) or 0
    s.js("() => window.__wbSpirit.handle(%s)" % repr(text).replace("'", '"'))
    s.wait("() => document.querySelectorAll('#spiritFeed .plan').length > %d" % int(n0), timeout_ms=wait_ms)
    s.js(CLICK_OK)
    s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=wait_ms)
    time.sleep(2.0)


def main() -> int:
    tok = login()
    n = 0
    with wb_session(width=1440, height=900, tag="r192f") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        # ① 树：先看外廓高度对不对，再抓帧（items() 回的是 spec，没有 mesh，别去 traverse）
        ask(s, "种一棵 6 米高的树")
        mat = s.js("""() => { const a = __wbSpirit.items().filter(i => i.shape === 'model');
          const o = a.filter(x => /树/.test(x.name || '')).pop(); if (!o) return null;
          return { name: o.name, h: +o.bb.h.toFixed(2), w: +o.bb.w.toFixed(2),
                   parts: (o.parts || []).length, mats: Array.from(new Set((o.parts || []).map(p => p.m))) }; }""")
        print("① 树:", mat)
        s.shot("r192-tree")
        n += dump(s, "r192-frame-tree.png")

        # ② 一组咖啡座
        ask(s, "摆个咖啡座，2 桌 4 椅")
        print("② 咖啡座:", s.js("() => __wbSpirit.sceneItems()"), "| 盒子:", s.js("() => __wbSpirit.syncBoxes()"))
        s.shot("r192-cafe")
        n += dump(s, "r192-frame-cafe.png")

        # ③ 思考窗截图（滚到那一张卡那里）
        th = s.js("() => __wbSpirit.thinks()")
        for i, t in enumerate(th or []):
            print("   思考窗[%d] %s | %d 行" % (i, t.get("title"), len(t.get("lines") or [])))
        n += dump(s, "r192-frame-think.png")

        print("话:", (s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-200)") or "").replace("\n", " / "))
        if errs:
            print("报错:", errs[:4])
        print("RESULT R192F-OK" if n >= 2 else "RESULT R192F-NOFRAME")
        return 0


if __name__ == "__main__":
    sys.exit(main())
