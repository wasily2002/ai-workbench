# -*- coding: utf-8 -*-
"""R146：精灵端到端流程取证（Playwright 版，替掉 r140 的手写 CDP）。

输出契约与 r140 保持一致（阶段名、迷你胶囊探针、楼立面近景、RESULT FLOW-OK），
这样 R140~R145 的报告与截图仍然对得上，只是"怎么拍"从手写 CDP 换成了 Playwright。

    & .venv\\Scripts\\python.exe scripts\\spirit_flow.py --w 420 --h 860 --say "占地 30 米，高 40 米的楼"

为什么不再手写 CDP：headless 进 ground 后会断 CDP（R139/R141/R142/R145 都是第 2~3 跑才成），
Playwright 自带等待/重试/回收，实测一次就过（见 docs/R146_REPORT.md）。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parent))
from wb_shot import OUTDIR, login, wb_session  # noqa: E402

STAGES = ["选址", "材料", "施工", "验收"]
# R146：阶段名按对象不同叫法不同（R141 的 SP_STEP_ALIAS）——
# 楼是 选址/材料/施工/验收，车是 选位/备件/装配/验收，物品是 选位/备件/摆放/验收。
# 旧脚本只认楼那套词，验物品时永远只识别到「验收」，误报 FLOW-PARTIAL（本轮踩到）。
ALIAS = {"选址": 0, "选位": 0, "材料": 1, "备件": 1, "施工": 2, "装配": 2, "摆放": 2, "验收": 3}


def parse_stages(stg: list[str]) -> dict[int, set[int]]:
    """从阶段文案里解析「第 N 步 · 阶段：…」，返回 {步号: 已到的阶段序号集合}。"""
    out: dict[int, set[int]] = {}
    for line in stg or []:
        m = re.match(r"第\s*(\d+)\s*步\s*·\s*([^：]+)：", str(line))
        if not m:
            continue
        step, name = int(m.group(1)), m.group(2).strip()
        idx = ALIAS.get(name)
        if idx is not None:
            out.setdefault(step, set()).add(idx)
    return out

# 四阶段在 SP.state 上都是 'work'，只能按气泡/#spiritFeed 里出现的阶段名去重（R140 的结论）
SP_STATE = """(() => { try {
  const s = window.__wbSpirit; if (!s) return 'no-spirit';
  const f = document.getElementById('spiritFeed');
  return JSON.stringify({ st: s.state(), blds: s.blds().length,
    stg: (s.stages ? s.stages().slice(-8).map(x => x.text) : []),
    feed: f ? f.innerText.replace(/\\s+/g, ' ').slice(-600) : '' });
} catch (e) { return 'ERR:' + e.message } })()"""

MINI = """(() => { const m = document.getElementById('spMini'), d = document.getElementById('spMiniDots');
  return JSON.stringify({ on: !!(m && m.classList.contains('on')),
    st: (window.__wbSpirit.state() || {}).st,
    stage: (document.getElementById('spMiniStage') || {}).textContent,
    txt: (document.getElementById('spMiniTxt') || {}).textContent,
    dots: d ? d.children.length : 0,
    disp: m ? getComputedStyle(m).display : null }); })()"""

CLICK_OK = """(() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === '就这么做');
  if (!b) return 'no-btn'; b.click(); return 'clicked'; })()"""

CLOSE = "(() => { const b = document.getElementById('spClose'); if (!b) return 'no-btn'; b.click(); return 'closed'; })()"


def mk_handle(say: str) -> str:
    return "(() => { try { return JSON.stringify(window.__wbSpirit.handle(%s)) } catch (e) { return 'ERR:' + e.message } })()" % json.dumps(say, ensure_ascii=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--w", type=int, default=420)
    ap.add_argument("--h", type=int, default=860)
    ap.add_argument("--tier", default="high")
    ap.add_argument("--say", default="占地 30 米，高 40 米的楼")
    ap.add_argument("--tag", default="r146")
    args = ap.parse_args()

    tok = login()
    seen: list[str] = []
    t0 = time.time()
    with wb_session(width=args.w, height=args.h, tag=args.tag) as s:
        s.goto_world(tier=args.tier, token=tok, land=True)
        print("surf:", s.js("() => JSON.stringify(window.__uni3d.surface())")[:200])

        print("open:", s.js("() => { window.__wbSpirit.open(); return 'opened' }"))
        print("state0:", s.js(SP_STATE))
        print("handle:", s.js(mk_handle(args.say)))
        s.wait("() => document.querySelectorAll('#spiritPanel button').length > 0", timeout_ms=20000)
        time.sleep(1.4)
        print("state1:", s.js(SP_STATE))
        s.shot("pre")

        print("click:", s.js(CLICK_OK))
        time.sleep(0.45)
        print("mini@t0:", s.js(MINI))

        shots: set[tuple[int, int]] = set()
        for i in range(60):
            time.sleep(1.1)
            st = str(s.js(SP_STATE))
            try:
                j = json.loads(st)
            except Exception:
                print(f"t{i}:", st[:160])
                continue
            steps = parse_stages(j.get("stg") or [])
            for step, idxs in sorted(steps.items()):
                for idx in sorted(idxs):
                    if (step, idx) in shots:
                        continue
                    shots.add((step, idx))
                    name = STAGES[idx]
                    seen.append(name)
                    if len(shots) <= 6:      # 一件东西 4 张就够，别把磁盘拍爆
                        s.shot("stage-%d-%d-%s" % (step, idx + 1, name))
                    if idx == 0 and step == 1:
                        # work 每段只驻留 1.4 s，读完要立刻读胶囊（R144 的结论：等 900 ms 就读不到了）
                        print("close@work:", s.js(CLOSE))
                        time.sleep(0.12)
                        print("mini@work:", s.js(MINI))
                        s.shot("mini-work")
                        print("reopen:", s.js("() => { const b = document.getElementById('spMini'); if (!b) return 'no-btn'; b.click(); return 'reopened' }"))
                        time.sleep(0.4)
            if j.get("st") in ("done", "idle") and shots and len(parse_stages(j.get("stg") or [])) >= 1:
                print("final-state-break at", i)
                break

        print("mini@done:", s.js(MINI))
        time.sleep(1.2)
        s.shot("done")
        final = s.js(SP_STATE)
        print("final:", final)
        try:
            stg_all = json.loads(final).get("stg") or []
        except Exception:
            stg_all = []
        print("blds:", s.js("() => JSON.stringify(window.__wbSpirit.blds())"))
        print("mats:", s.js("() => JSON.stringify(window.__wbSpirit.mats())"))

        # 楼立面近景：__wbShotAt 直接渲 dataURL（判定"外墙有没有窗"的唯一证据）
        du = s.js("""(() => { try { const b = window.__wbSpirit.blds(); if (!b.length) return null;
            const o = b[b.length - 1];
            return window.__wbShotAt(o.x, o.h * 0.55, o.z, Math.max(52, o.w * 2.2), 900); }
            catch (e) { return 'ERR:' + e.message } })()""")
        if isinstance(du, str) and du.startswith("data:image"):
            raw = base64.b64decode(du.split(",", 1)[1])
            p = OUTDIR / f"{args.tag}-bld-near.jpg"
            p.write_bytes(raw)
            print("[bld-near] ->", p, len(raw), "bytes")
        else:
            print("bld-near:", du)

        print("followShot:", s.js("() => { try { const x = window.__uni3d.followShot(); return x ? 'ok' : String(x) } catch (e) { return 'ERR:' + e.message } }"))
        time.sleep(2.0)
        s.shot("done-near")

    steps_seen = parse_stages(stg_all)
    four = any(len(v) >= 4 for v in steps_seen.values())
    print("steps:", {k: sorted(v) for k, v in sorted(steps_seen.items())},
          "four:", four, "elapsed %.1fs" % (time.time() - t0))
    print("RESULT", "FLOW-OK" if four else "FLOW-PARTIAL")
    return 0 if len(seen) >= 4 else 1


if __name__ == "__main__":
    sys.exit(main())
