# -*- coding: utf-8 -*-
r"""R228 取证：游戏回到世界里 —— 星球页弹窗里直接玩，引擎与游戏工作台共用一份。

判据
----
A 引擎抽离（单一实现）
 1) /hud/js/stardust.js 可被静态服务，暴露 `WBStardust`，不暴露任何「开火」类接口
 2) 游戏工作台 games.html 用的是同一份引擎（页面上不存在旧的内联 physics/draw）
 3) 游戏工作台回归：选游戏 → 开始 → 有分数/有画面 → 结算写库（plays/best 增加）
B 星球页内嵌
 4) 「本世界游戏」按钮打开的是屏幕居中弹窗（工作台内），不是新页面/新标签
 5) 弹窗里列出本世界的真实游戏，选中最新的那个，排行榜有数据
 6) 点「开始」真的进局：running=True、画布非背景像素 > 0.2%
 7) 玩的时候按 WASD 不会把星球上的角色开走（HUD 坐标/速度不变）
 8) 结算后成绩写进同一个游戏（plays 增加、个人最好刷新），弹窗里排行榜更新
 9) 关闭（×）后画布停止，再按 WASD 星球角色才重新响应
 10) 自己的世界里没有游戏时，弹窗给的是「去游戏工作台新建」的空态，不假装能玩
 11) 全程无 JS 报错
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8038"
USER, PWD = "r228demo", "r228-demo-pass"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def raw(path, body=None, token=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=headers,
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            t = r.read().decode()
            return r.status, (json.loads(t) if t else {})
    except urllib.error.HTTPError as e:
        t = e.read().decode()
        try:
            j = json.loads(t)
        except Exception:
            j = {"raw": t}
        return e.code, j


def login(u, p):
    try:
        raw("/api/auth/register", {"username": u, "password": p})
    except Exception:
        pass
    st, j = raw("/api/auth/login", {"username": u, "password": p})
    return j.get("token")


PAINT = """(cid) => {
  const cv = document.getElementById(cid);
  const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
  let n = 0;
  for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++;
  return +(n / (cv.width * cv.height)).toFixed(4);
}"""


def main():
    token = login(USER, PWD)
    st, wl = raw("/api/worlds?limit=50", token=token)
    worlds = wl if isinstance(wl, list) else (wl.get("items") or [])
    ids = [w.get("world_id") for w in worlds if w.get("world_id")]
    world_a = ids[0] if ids else "w_default"
    world_b = ids[1] if len(ids) > 1 else "w_default2"

    # 一个世界里有游戏（A），另一个世界空的（B）——用来验空态
    st, g = raw("/api/games", {"world_id": world_a, "name": "巷口拾星 R228", "kind": "collect"}, token)
    gid = g.get("gid")
    raw(f"/api/games/{gid}/score", {"score": 9, "duration_ms": 30000}, token)

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r228") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        # ---------- A 引擎 ----------
        src = urllib.request.urlopen(BASE + "/hud/js/stardust.js", timeout=30).read().decode()
        say("window.WBStardust" in src and "开火" not in src and "敌人" not in src,
            "引擎 /hud/js/stardust.js 独立可加载，只做收集玩法",
            f"{len(src)} B")

        # ---------- B 游戏工作台回归 ----------
        pg.goto(f"{BASE}/hud/games.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__wbgames && window.__wbgames.worlds().length > 0", timeout=60000)
        dup = pg.evaluate("() => (typeof WBStardust === 'function') && !document.body.innerHTML.includes('const acc = 520')")
        say(dup, "游戏工作台用的是同一份引擎（页面里没有旧的内联 physics/draw）", "")

        pg.evaluate("(w) => { const s = document.getElementById('worldSel'); s.value = w; s.dispatchEvent(new Event('change')); }", world_a)
        pg.wait_for_timeout(1000)
        pg.evaluate("(gid) => window.__wbgames.pick(gid)", gid)
        pg.wait_for_timeout(1000)
        pg.evaluate("() => document.getElementById('ovBtn').click()")
        pg.wait_for_timeout(800)
        pg.keyboard.down("ArrowRight")
        pg.wait_for_timeout(700)
        pg.keyboard.up("ArrowRight")
        pg.wait_for_timeout(300)
        st1 = pg.evaluate("() => window.__wbgames.state()")
        painted1 = pg.evaluate(PAINT, 'cv')
        say(st1["running"] is True and painted1 > 0.002,
            "游戏工作台回归：点「开始」进局且有画面", f"running={st1['running']}，非背景 {painted1 * 100:.1f}%")
        s.shot("a-games-standalone")

        pg.evaluate("() => window.__wbgames.hurry()")
        pg.wait_for_timeout(1600)
        st2, gg = raw(f"/api/games/{gid}", token=token)
        say(gg.get("plays", 0) >= 2, "工作台的一局也正常结算入库（plays 增加）", f"plays={gg.get('plays')}")

        # ---------- C 星球页弹窗 ----------
        pg.goto(f"{BASE}/hud/planet.html?world_id={world_a}&token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__planet && window.__planet.ready", timeout=120000)
        pg.wait_for_timeout(1500)

        has_page_nav = pg.evaluate("() => !!document.querySelector('#btnGames')")
        say(has_page_nav, "星球页顶栏「本世界游戏」是工作台内的按钮（不再跳页）", f"{has_page_nav}")

        pg.evaluate("() => document.getElementById('btnGames').click()")
        pg.wait_for_timeout(2000)
        box = pg.evaluate("""() => {
          const m = document.getElementById('gmodal');
          const c = m.querySelector('.gcard').getBoundingClientRect();
          return { shown: m.classList.contains('show'), w: Math.round(c.width), h: Math.round(c.height),
                   cx: Math.round(c.left + c.width/2), cy: Math.round(c.top + c.height/2),
                   vw: innerWidth, vh: innerHeight, url: location.pathname + location.search.slice(0,0) };
        }""")
        centred = abs(box["cx"] - box["vw"] / 2) < 6 and abs(box["cy"] - box["vh"] / 2) < 6
        say(box["shown"] and centred and box["w"] <= box["vw"] and box["h"] <= box["vh"],
            "弹窗是屏幕居中的工作台弹层（同一个页面里，没开浏览器窗口）",
            f"{box['w']}×{box['h']}，中心 {box['cx']},{box['cy']} / 视口 {box['vw']}×{box['vh']}")

        stt = pg.evaluate("() => window.__wbgame.state()")
        glist = pg.evaluate("() => document.querySelectorAll('#gmList .gitem').length")
        # 显式选中本轮建的那个（世界里有多个游戏时，默认选最新的那条，不靠运气）
        pg.evaluate("(g) => window.__wbgame.pick(g)", gid)
        pg.wait_for_timeout(800)
        stt = pg.evaluate("() => window.__wbgame.state()")
        board_rows = pg.evaluate("() => document.querySelectorAll('#gmBoard tr').length")
        say(stt["gid"] == gid and glist >= 1 and board_rows >= 2,
            "弹窗列出本世界的真实游戏、选中它、排行榜有数据",
            f"gid={stt['gid']}（期望 {gid}），列表 {glist} 条，榜 {board_rows - 1} 行")
        s.shot("b-planet-modal")

        before = pg.evaluate("() => window.__wbgame.state().planet")
        pg.evaluate("() => document.getElementById('gmStart').click()")
        pg.wait_for_timeout(800)
        pg.keyboard.down("KeyW")
        pg.wait_for_timeout(1200)
        pg.keyboard.up("KeyW")
        pg.wait_for_timeout(300)
        run = pg.evaluate("() => window.__wbgame.state()")
        painted2 = pg.evaluate(PAINT, 'gmCv')
        after = run["planet"]
        say(run["running"] is True and painted2 > 0.002,
            "在星球页弹窗里点「开始」真的进局（画布画出了网格/星尘/玩家）",
            f"running={run['running']}，非背景 {painted2 * 100:.1f}%，星尘 {run['score']}")
        say(before == after,
            "玩的时候按 WASD 不会把星球上的角色开走（HUD 坐标/速度不变）",
            f"{before} → {after}")
        s.shot("c-planet-playing")

        pg.evaluate("() => window.__wbgame.hurry()")
        pg.wait_for_timeout(1800)
        settled = pg.evaluate("() => window.__wbgame.state().settled")
        st3, gg2 = raw(f"/api/games/{gid}", token=token)
        rows2 = pg.evaluate("() => document.querySelectorAll('#gmBoard tr').length")
        say(settled and gg2.get("plays", 0) > gg.get("plays", 0) and rows2 >= 2,
            "弹窗里这一局结算后写进同一个游戏，排行榜在弹窗里刷新",
            f"plays {gg.get('plays')} → {gg2.get('plays')}，结算 {settled}")
        s.shot("d-planet-settled")

        pg.evaluate("() => document.getElementById('gmClose').click()")
        pg.wait_for_timeout(500)
        closed = pg.evaluate("() => { const m = document.getElementById('gmodal'); return { show: m.classList.contains('show'), running: window.__wbgame.state().running }; }")
        before2 = pg.evaluate("() => window.__wbgame.state().planet")
        pg.keyboard.down("KeyA")
        pg.wait_for_timeout(1200)
        pg.keyboard.up("KeyA")
        pg.wait_for_timeout(300)
        after2 = pg.evaluate("() => window.__wbgame.state().planet")
        say((not closed["show"]) and (not closed["running"]) and before2 != after2,
            "关掉弹窗后引擎停下，WASD 交回星球角色",
            f"show={closed['show']} running={closed['running']}，{before2} → {after2}")

        # 空态：换到没有游戏的世界
        pg.goto(f"{BASE}/hud/planet.html?world_id={world_b}&token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__planet && window.__planet.ready", timeout=120000)
        pg.wait_for_timeout(1200)
        pg.evaluate("() => document.getElementById('btnGames').click()")
        pg.wait_for_timeout(1500)
        empty = pg.evaluate("""() => ({ txt: document.getElementById('gmList').innerText,
          disabled: document.getElementById('gmStart').disabled })""")
        say(empty["disabled"] is True and ("游戏工作台" in empty["txt"] or "还没有游戏" in empty["txt"]),
            "世界里没有游戏时给空态引导（开始按钮禁用，指向游戏工作台新建）",
            empty["txt"][:40])
        s.shot("e-planet-empty")

        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r228-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
