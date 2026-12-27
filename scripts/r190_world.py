# -*- coding: utf-8 -*-
"""R190 取证：世界里的"一句话建模"。

验的是一条完整链路（不是单元函数）：
  精灵输入条说「做一个 1.2 米的餐桌」
  → /api/model3d/compose 出真构件
  → 计划卡（带预演「现状 → 预演」两张图）
  → 点「就这么做」走四段工序（选位/备料/建模/验收）
  → 世界里真的多出一件 shape='model' 的物品，parts 齐全、落点不压通道
  → 结果帧截图

再验副驾那条入口带过来的深链：?build=…&embed=1（窗体内不叠一层菜单）。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wb_shot import BASE, OUTDIR, login, wb_session  # noqa: E402

SHOT_DIR = Path(os.getenv("WB_SHOT_DIR") or r"D:\wbshots")


def plan_cfg():
    return {
        "viewport": {"width": 1440, "height": 900},
    }


def main() -> int:
    fails: list[str] = []
    tok = login()
    with wb_session(width=1440, height=900, tag="r190") as s:
        s.goto_world(tier="high", token=tok)
        s.wait("() => typeof window.__wbSpirit === 'object'", timeout_ms=60000)
        s.js("() => window.__wbSpirit.open()")
        s.page.wait_for_timeout(600)

        # 1) 这个句子在旧解析里不该被吃掉（否则它会走楼/车/物品分支）
        parsed = s.js("() => JSON.stringify(window.__wbSpirit.parse('做一个 1.2 米的餐桌'))")
        print("spParse:", parsed)
        if parsed.strip() != "[]":
            fails.append("「做一个 1.2 米的餐桌」被旧意图吞了：%s" % parsed)

        # 2) 走建模兜底
        t0 = time.time()
        s.js("() => window.__wbSpirit.handle('做一个 1.2 米的餐桌')")
        s.wait("() => document.querySelectorAll('#spiritFeed .plan').length > 0", timeout_ms=30000)
        print("plan card in %.1fs" % (time.time() - t0))
        card = s.js("""() => {
          const p = [...document.querySelectorAll('#spiritFeed .plan')].pop();
          const rows = [...p.querySelectorAll('tr')].map(r => [...r.children].map(c => c.textContent.trim()));
          const pre = [...p.querySelectorAll('.side img')].map(i => i.getAttribute('src') ? i.getAttribute('src').length : 0);
          return JSON.stringify({rows, pre, cap: (p.querySelector('.cap') || {}).textContent || ''});
        }""")
        print("card:", card[:600])
        cj = json.loads(card)
        if len(cj["rows"]) < 2 or "做一个" not in cj["rows"][1][0]:
            fails.append("计划卡第一行没写出「做一个…」：%s" % cj["rows"][:2])
        if len(cj["pre"]) < 2:
            fails.append("预演图不是两张（现状/预演）：%s" % cj["pre"])
        s.shot("a-plan")

        # 3) 确认执行
        s.js("() => { const b = [...document.querySelectorAll('#spiritFeed .plan .pbtn.primary')].pop(); b.click(); }")
        ok = False
        for _ in range(120):
            n = s.js("() => (window.__wbSpirit.items() || []).filter(i => i && i.shape === 'model').length")
            if n and int(n) > 0:
                ok = True
                break
            s.page.wait_for_timeout(500)
        if not ok:
            fails.append("等了 60 s，世界里没有出现 shape=model 的物品")
        s.page.wait_for_timeout(1200)
        info = s.js("""() => {
          const it = (window.__wbSpirit.items() || []).filter(i => i && i.shape === 'model').pop() || null;
          return JSON.stringify({it: it ? {name: it.name, bb: it.bb, n: (it.parts||[]).length, from: it.from} : null,
            stages: (window.__wbSpirit.stages() || []).slice(-8).map(x => x.text),
            log: (window.__wbSpirit.log ? window.__wbSpirit.log() : []).slice(-3)});
        }""")
        print("result:", info[:1000])
        ij = json.loads(info)
        if not ij["it"]:
            fails.append("items 里读不到模型件")
        else:
            if ij["it"]["n"] < 3:
                fails.append("构件数太少：%s" % ij["it"]["n"])
            bb = ij["it"]["bb"] or {}
            if abs(float(bb.get("w", 0)) - 1.2) > 0.35:
                fails.append("外廓宽不是 1.2 m 量级：%s" % bb)
        st = " ".join(ij["stages"])
        for need in ["选位", "备料", "建模", "验收"]:
            if need not in st:
                fails.append("四段工序缺「%s」：%s" % (need, st))
        # 落点必须真的在铺装人行道上：deckY 的判据是 |x| >= 7（STREET_HALF），
        # 老物品线 6.4 其实压在南北向沥青上。实测第一次就把餐桌摆到车道边线了。
        import re
        mm = re.search(r"落在 x=([\d.]+) m、z=([\d.]+) m", st)
        if not mm:
            fails.append("阶段文案里读不到落点坐标：%s" % st)
        elif float(mm.group(1)) < 7.0:
            fails.append("模型落在车道上（x=%.2f < 7.0）" % float(mm.group(1)))
        else:
            print("落点 x=%.2f m（人行道内侧）" % float(mm.group(1)))
        s.shot("b-world")
        # 结果帧本身（面板里那张 760 宽的真渲染）单独存一张，避免把面板遮住场景当成证据
        try:
            s.page.locator('#spiritFeed img[alt="结果"]').last.screenshot(path=str(SHOT_DIR / "r190-b-result.png"))
            print("[b-result] ->", SHOT_DIR / "r190-b-result.png")
        except Exception as e:  # 结果帧不是必须断言项
            print("result frame shot failed:", e)

        # 3.5) 原位修订：说「再高一点」，世界里的那一件要真的变高（xf.s 的三轴缩放）
        h0 = s.js("() => { const it = (window.__wbSpirit.items()||[]).filter(i=>i&&i.shape==='model').pop(); return it && it.bb ? it.bb.h : 0; }")
        s.js("() => window.__wbSpirit.handle('再高一点')")
        grew = False
        for _ in range(60):
            s.page.wait_for_timeout(500)
            h1 = s.js("() => { const it = (window.__wbSpirit.items()||[]).filter(i=>i&&i.shape==='model').pop(); return it && it.bb ? it.bb.h : 0; }")
            if h1 and h0 and float(h1) > float(h0) + 0.01:
                grew = True
                break
        print("revise: h %s -> %s" % (h0, h1 if 'h1' in dir() else '?'))
        if not grew:
            fails.append("说「再高一点」之后模型高度没变（%.2f）" % float(h0 or 0))
        s.page.wait_for_timeout(1200)
        try:
            s.page.locator('#spiritFeed img[alt="结果"]').last.screenshot(path=str(SHOT_DIR / "r190-e-revise.png"))
            print("[e-revise] ->", SHOT_DIR / "r190-e-revise.png")
        except Exception as e:
            print("revise shot failed:", e)
        s.shot("e-panel")
        # 把镜头挪到工地、收起面板，拍一张「世界里真的多了这件东西」。
        # 必须放在修订之后：spWatch 会把主相机挪到高空，之后 spShotAt 的机位候选
        # 会从这个高空位出发，结果帧被推得很远（实测修订那张就拍成了远景）。
        try:
            s.js("() => { const b = document.getElementById('spWatch'); if (b) b.click(); }")
            s.page.wait_for_timeout(2600)
            s.js("() => { const b = document.getElementById('spClose'); if (b) b.click(); }")
            s.page.wait_for_timeout(900)
            s.shot("d-look")
        except Exception as e:
            print("look shot failed:", e)

        # 4) 深链 + embed（副驾「放进世界」那条路）
        from urllib.parse import quote
        from wb_shot import ENTER_SURF_JS
        s.page.goto(BASE + "/hud/universe3d.html?tier=high&land=1&embed=1&build="
                    + quote("做个书架，1.8 米高"),
                    wait_until="domcontentloaded")
        s.page.wait_for_function("() => typeof window.__uni3d === 'object'", timeout=90000)
        s.page.wait_for_function(
            "() => { try { return (window.__uni3d.targets() || []).length > 0 } catch (e) { return false } }",
            timeout=120000)
        for _ in range(40):
            stt = s.page.evaluate(ENTER_SURF_JS)
            if stt == "already" or str(stt).startswith("enter:"):
                break
            time.sleep(0.5)
        s.page.wait_for_function("() => { try { return window.__uni3d.surface().active === true } catch(e){ return false } }",
                                 timeout=150000)
        nav = s.js("() => { const n = document.getElementById('hudNav'); return n ? getComputedStyle(n).display : 'none'; }")
        print("embed hudNav display:", nav)
        if nav != "none":
            fails.append("embed 模式仍显示左侧菜单：%s" % nav)
        s.page.wait_for_function("() => document.querySelectorAll('#spiritFeed .plan').length > 0", timeout=40000)
        card2 = s.js("""() => { const p = [...document.querySelectorAll('#spiritFeed .plan')].pop();
          return JSON.stringify([...p.querySelectorAll('tr')].map(r => [...r.children].map(c => c.textContent.trim()))); }""")
        print("deep-link card:", card2[:400])
        if "书架" not in card2:
            fails.append("深链没带出「书架」：%s" % card2)
        s.shot("c-embed")

    print("")
    if fails:
        print("FAIL %d:" % len(fails))
        for f in fails:
            print("  - " + f)
        return 1
    print("RESULT R190-OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
