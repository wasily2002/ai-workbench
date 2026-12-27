# -*- coding: utf-8 -*-
"""R154 单点诊断：桶的刚体动了，实例矩阵到底动没动；桶在画面里到底渲染没渲染。"""
import json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import login, wb_session   # noqa: E402

TICK = ("() => { for (let i = 0; i < 6; i++) window.__wbPhy.tick(1 / 120); return 'ok'; }")


def run(s, sec):
    for _ in range(max(1, int(round(sec / 0.05)))):
        s.js(TICK)


def J(s, code):
    r = s.js("() => JSON.stringify(" + code + ")")
    return json.loads(r) if isinstance(r, str) else r


with wb_session(width=1280, height=800, tag="probe154") as s:
    s.goto_world(token=login())
    for _ in range(60):
        if s.js("() => window.__wbPhy && window.__wbPhy.stat().ready ? 1 : 0"):
            break
        time.sleep(0.5)
    print("PHY ready", flush=True)

    st = J(s, "window.__wbPhy.stat()")
    print("stat:", {k: st[k] for k in ("ready", "props", "propsDyn", "propErr")}, flush=True)

    d0 = J(s, "window.__wbVeh.propDyn()")
    print("propDyn n=%s mass0=%s live=%s" % (d0["n"], d0["mass0"], d0["live"]), flush=True)

    mi = J(s, "window.__wbVeh.props(100000).filter(p => p.k === 1)[0].mi")
    print("pick mi =", mi, flush=True)
    print("before:", J(s, f"window.__wbVeh.propOne({mi})"), flush=True)

    # 踢它一脚，看刚体与实例矩阵是否一起动
    print("kick:", J(s, f"window.__wbVeh.propKick({mi}, 120, 60, 0)"), flush=True)
    run(s, 0.8)
    print("after :", J(s, f"window.__wbVeh.propOne({mi})"), flush=True)

    # 站到这个桶旁边俯视
    p = J(s, f"window.__wbVeh.propOne({mi})")
    s.js("() => { window.__uni3d.drive(false); return 'ok'; }")
    run(s, 0.2)
    s.js(f"() => {{ window.__uni3d.pos({p['x'] + 1.6:.2f}, {p['z'] + 1.6:.2f}); return 'ok'; }}")
    s.js("() => { window.__uni3d.view(-0.9, 0.785); return 'ok'; }")
    run(s, 0.1)
    s.shot("one")
    print("shot one at", p["x"], p["z"], flush=True)
