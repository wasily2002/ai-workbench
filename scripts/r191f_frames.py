# -*- coding: utf-8 -*-
"""R191 取证帧：直接扒对话区里那两张"真渲染"的图（结果帧/挪完帧），不用整页截图。

整页截图拍的是第三人称街景，桌子在人行道边、夜里又小，肉眼认不出来；
而精灵每一步的结果帧就是相机对着那件东西拍的一帧，那才是证据。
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


def main() -> int:
    tok = login()
    with wb_session(width=1440, height=900, tag="r191f") as s:
        errs = []
        s.page.on("pageerror", lambda e: errs.append(str(e)))
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=90000)
        s.wait("() => __wbSpirit.state() === 'idle'", timeout_ms=60000)

        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => !!document.querySelector('#spiritFeed .plan')", timeout_ms=60000)
        s.js(CLICK_OK)
        s.wait("() => __wbSpirit.items().some(i => i.shape === 'model') && __wbSpirit.state() === 'idle'", timeout_ms=120000)
        time.sleep(1.5)
        print("建好:", s.js("() => __wbSpirit.modelBoxes()"))
        n = dump(s, "r191-frame-build.png")

        s.js("() => window.__wbSpirit.handle('把桌子挪到我面前')")
        time.sleep(6.0)
        print("挪后:", s.js("() => __wbSpirit.modelBoxes()"))
        n += dump(s, "r191-frame-move.png")

        print("话:", (s.js("() => (document.querySelector('#spiritFeed')||{}).innerText.slice(-160)") or "").replace("\n", " / "))
        if errs:
            print("报错:", errs[:4])
        print("RESULT R191F-OK" if n >= 1 else "RESULT R191F-NOFRAME")
        return 0


if __name__ == "__main__":
    sys.exit(main())
