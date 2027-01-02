# -*- coding: utf-8 -*-
"""R251 截图 + 「浮窗让 GPU」实测（走仓库统一的 wb_shot，用本机 Chrome，不外弹窗口）。

    $env:WB_BASE='http://127.0.0.1:8066'
    $env:WB_SHOT_DIR='D:\wbshots'
    .\.venv\Scripts\python.exe scripts\r251_shot.py
"""
from __future__ import annotations

import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
from scripts.wb_shot import BASE, wb_session  # noqa: E402


def main():
    with wb_session(width=1500, height=950, tag="r251", gpu=False) as s:
        p = s.page

        p.goto(BASE + "/hud/admin.html", wait_until="domcontentloaded")
        p.wait_for_function("() => document.getElementById('apPill').textContent !== '读取中'", timeout=20000)
        p.wait_for_timeout(400)
        s.shot("a-admin")

        p.goto(BASE + "/hud/settings.html", wait_until="domcontentloaded")
        p.wait_for_function("() => document.getElementById('ltPill').textContent !== '读取中'", timeout=20000)
        p.evaluate("() => document.getElementById('ltPill').scrollIntoView({block:'center'})")
        p.wait_for_timeout(400)
        s.shot("b-settings-trust")

        p.goto(BASE + "/login.html", wait_until="domcontentloaded")
        p.wait_for_timeout(600)
        s.shot("c-login")

        # ---- 浮窗里跑 3D 时，宿主页让出 GPU ----
        p.goto(BASE + "/hud/home.html", wait_until="domcontentloaded")
        p.wait_for_function("() => typeof window.WBWin === 'object'", timeout=20000)
        p.wait_for_timeout(600)
        before = p.evaluate("() => document.documentElement.dataset.hudPaused || '0'")
        p.evaluate("() => WBWin.open({title:'门牌号链（测试浮窗）', url:'/hud/chain3d.html', w:520, h:340})")
        p.wait_for_timeout(1600)
        during = p.evaluate("() => document.documentElement.dataset.hudPaused || '0'")
        s.shot("d-float-pause")
        p.evaluate("() => WBWin.closeAll()")
        p.wait_for_timeout(1200)
        after = p.evaluate("() => document.documentElement.dataset.hudPaused || '0'")

    print("[pause-gate] before=%s during=%s after=%s" % (before, during, after))
    assert during == "1", "开着 3D 浮窗时宿主页没有暂停"
    assert after == "0", "关掉浮窗后宿主页没有恢复"
    print("pause-gate ok")


main()
