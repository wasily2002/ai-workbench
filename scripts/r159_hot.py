"""R159 取证：热更新链路端到端（两条场景）。

「改文件 → 页面自己换代（不重启服务、不手动刷新）→ 站在哪儿、朝哪儿、在不在车里 全部接上」

链路：`hud/universe3d.html` 每 3 s 问 `GET /api/hud/version`（内容 sha1 前 12 位）；
版本一变，把 `planet / px / pz / pitch / yaw / driving` 写进 sessionStorage，
`location.replace` 到带 `v=<新版本>` 的同一地址；新页面**自己把地表要回来**
（`?land=1` 在 mid/high 档不会自动落，实测停在 idle），落地后按 250 ms 连压到引擎不再抢。

场景 A（走）  —— 站到 (18, 62) yaw 0.6 pitch −0.05，改文件一句话，换代后比对
场景 B（开车）—— 上车开到街心，改文件一句话，换代后必须仍在车上、车还在原处

判据（每条都要真）：URL 带新 `v=` / `reloads ≥ 1` / `settled === true` / 站位差 < 1 m /
视角差 < 0.05 rad / `ver` 等于接口新版本（新内容确实生效）
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(r"D:\wasily-work\ai-workbench")))
from scripts.wb_shot import BASE, login, wb_session   # noqa: E402

HTML = Path(r"D:\wasily-work\ai-workbench\hud\universe3d.html")
POSE = {"px": 18.0, "pz": 62.0, "pitch": -0.05, "yaw": 0.6}

POS_JS = ("() => { const S = window.__uni3d.surface();"
          " return JSON.stringify({ px: +S.px.toFixed(2), pz: +S.pz.toFixed(2),"
          " yaw: +S.yaw.toFixed(3), pitch: +S.pitch.toFixed(3), mode: S.mode }) }")
SET_JS = ("(() => { const U = window.__uni3d; if (U.driving()) U.drive(false);"
          " U.pos(%(px)s, %(pz)s); U.view(%(pitch)s, %(yaw)s); return 'ok' })()" % POSE)
TOAST_JS = "() => { const e = document.getElementById('toast'); return e && e.classList.contains('show') ? e.textContent : ''; }"


def J(s, expr):
    return json.loads(s.js(expr))


def ground(s, ms=180000):
    s.page.wait_for_function(
        "() => { try { return (window.__uni3d.surface() || {}).mode === 'ground' } catch (e) { return false } }",
        timeout=ms)


def safe_eval(s, expr, default=None):
    try:
        return s.page.evaluate(expr)
    except Exception:
        return default


def wait_hot_done(s, tag, shot_prefix):
    """等页面自己换代 + 回来 + 压住站位，并在 toast 还亮着时截图。"""
    replaced = False
    t0 = time.time()
    for i in range(150):                     # ≤ 150 s
        s.page.wait_for_timeout(1000)
        href = safe_eval(s, "() => location.href", "")
        if href and "v=" in href:
            replaced = True
            break
        if i % 20 == 19:
            print("   …%s 等换代 %ds" % (tag, i + 1), flush=True)
    dt = time.time() - t0
    back = False
    toast_txt = ""
    if replaced:
        try:
            ground(s)
            back = True
        except Exception as e:
            print("   回来失败", e, flush=True)
        # 压住站位那一刻会弹 toast，趁它还亮着拍
        any_toast = ""
        for _ in range(60):
            txt = safe_eval(s, TOAST_JS, "") or ""
            if txt and not any_toast:
                any_toast = txt
                try:
                    s.shot(shot_prefix + "-after")
                except Exception as e:
                    print("[shot] fail", e, flush=True)
            if "已热更新" in txt:
                toast_txt = txt
                try:
                    s.shot(shot_prefix + "-hot")
                except Exception:
                    pass
                break
            s.page.wait_for_timeout(250)
        if not toast_txt:
            toast_txt = any_toast
    s.page.wait_for_timeout(2000)
    return {"replaced": replaced, "second": round(dt, 1), "back": back, "toast": toast_txt}


orig = HTML.read_bytes()
res = {"ok": False, "cases": {}}
try:
    with wb_session(width=1100, height=680, tag="r159") as s:
        tok = login()
        s.goto_world(tier="mid", token=tok, land=True)
        ground(s)

        # ================= 场景 A：站着 =================
        hot0 = J(s, "() => JSON.stringify({ on: window.__wbHot.on, ver: window.__wbHot.ver,"
                    " reloads: window.__wbHot.reloads })")
        print("A 起页", json.dumps(hot0, ensure_ascii=False), flush=True)
        pose0 = None
        for _ in range(12):
            s.js(SET_JS)
            s.page.wait_for_timeout(350)
            pose0 = J(s, POS_JS)
            if abs(pose0["px"] - POSE["px"]) < 0.6 and abs(pose0["pz"] - POSE["pz"]) < 0.6:
                break
        print("A 站位", json.dumps(pose0, ensure_ascii=False), flush=True)
        s.shot("before")

        HTML.write_bytes(orig + b"\n<!-- r159-hot-probe-a -->\n")
        print("A 已改文件", HTML.stat().st_size, "bytes", flush=True)
        ra = wait_hot_done(s, "A", "hot")
        pose1 = J(s, POS_JS)
        hot1 = J(s, "() => JSON.stringify({ ver: window.__wbHot.ver, reloads: window.__wbHot.reloads,"
                    " resumed: window.__wbHot.resumed, puts: window.__wbHot.puts,"
                    " settled: window.__wbHot.settled, trace: window.__wbHot.trace,"
                    " err: window.__wbHot.lastErr })")
        api = J(s, "() => fetch('/api/hud/version?path=universe3d.html',{cache:'no-store'})"
                   ".then(r=>r.text())")
        live = s.js("() => fetch('/hud/universe3d.html',{cache:'no-store'}).then(r=>r.text())"
                    ".then(t => t.indexOf('r159-hot-probe-a') >= 0)")
        dpx = abs(pose1["px"] - pose0["px"])
        dpz = abs(pose1["pz"] - pose0["pz"])
        dyaw = abs(pose1["yaw"] - pose0["yaw"])
        okA = (ra["replaced"] and ra["back"] and hot1["reloads"] >= 1 and hot1["settled"] is True
               and hot1["ver"] == api.get("ver") and live
               and dpx < 1.0 and dpz < 1.0 and dyaw < 0.05)
        res["cases"]["walk"] = {"ok": okA, "second": ra["second"], "toast": ra["toast"],
                                "reloads": hot1["reloads"], "resumed": hot1["resumed"],
                                "puts": hot1["puts"], "settled": hot1["settled"],
                                "ver": hot1["ver"], "apiVer": api.get("ver"), "live": live,
                                "dpx": round(dpx, 2), "dpz": round(dpz, 2), "dyaw": round(dyaw, 3),
                                "pose0": pose0, "pose1": pose1, "trace": hot1["trace"]}
        print("A 结果", json.dumps(res["cases"]["walk"], ensure_ascii=False), flush=True)

        # ================= 场景 B：开车 =================
        safe_eval(s, "() => { const U = window.__uni3d; U.pos(0, 40); U.view(-0.06, 0);"
                     " if (!U.driving()) U.drive(true); return 'ok' }")
        s.page.wait_for_timeout(1800)
        DRIVE_JS = ("() => { const U = window.__uni3d; const c = U.car(); const S = U.surface();"
                    " return JSON.stringify({ driving: U.driving(), cx: c && c.x, cz: c && c.z,"
                    " px: +S.px.toFixed(2), pz: +S.pz.toFixed(2), mode: S.mode,"
                    " kmh: U.driving() ? Math.round((Math.abs(U.car().v) || 0) * 3.6) : 0 }) }")
        raw0 = safe_eval(s, DRIVE_JS, "{}")
        drive0 = json.loads(raw0) if raw0 and raw0 != "{}" else {}
        print("B 开车", json.dumps(drive0, ensure_ascii=False), flush=True)
        try:
            s.shot("drive-before")
        except Exception:
            pass

        HTML.write_bytes(orig + b"\n<!-- r159-hot-probe-b -->\n")
        print("B 已改文件", HTML.stat().st_size, "bytes", flush=True)
        rb = wait_hot_done(s, "B", "hot-drive")
        raw1 = safe_eval(s, DRIVE_JS, "{}")
        drive1 = json.loads(raw1) if raw1 and raw1 != "{}" else {}
        hot2 = json.loads(safe_eval(
            s, "() => JSON.stringify({ ver: window.__wbHot.ver, reloads: window.__wbHot.reloads,"
               " settled: window.__wbHot.settled, state: window.__wbHot.state })", "{}") or "{}")
        api2 = json.loads(safe_eval(
            s, "() => fetch('/api/hud/version?path=universe3d.html',{cache:'no-store'})"
               ".then(r=>r.text())", "{}") or "{}")
        ddx = abs((drive1.get("cx") or 0) - (drive0.get("cx") or 0))
        ddz = abs((drive1.get("cz") or 0) - (drive0.get("cz") or 0))
        okB = (rb["replaced"] and rb["back"] and drive1.get("driving") is True
               and drive1.get("mode") == "ground" and ddx < 2.0 and ddz < 2.0
               and hot2.get("ver") == api2.get("ver"))
        res["cases"]["drive"] = {"ok": okB, "second": rb["second"], "toast": rb["toast"],
                                 "driving": bool(drive1.get("driving")), "dcx": round(ddx, 2),
                                 "dcz": round(ddz, 2), "before": drive0, "after": drive1,
                                 "ver": hot2.get("ver"), "apiVer": api2.get("ver"),
                                 "settled": hot2.get("settled")}
        print("B 结果", json.dumps(res["cases"]["drive"], ensure_ascii=False), flush=True)

        res["ok"] = bool(okA and okB)
        print("RESULT", json.dumps(res, ensure_ascii=False), flush=True)
finally:
    HTML.write_bytes(orig)                    # 还原文件
    print("还原", len(orig), "bytes", flush=True)

print("OUT", json.dumps(res, ensure_ascii=False))
