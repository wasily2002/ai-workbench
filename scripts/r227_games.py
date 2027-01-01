# -*- coding: utf-8 -*-
r"""R227 取证：① 宇宙页去掉战争功能 ② 游戏系统只在「自己的世界」里。

用户原话：「那个小方块消除功能不要，这个系统里边不实现战争功能，但是可以在自己的世界
里边建立游戏系统，里边可以实现」。

判据
----
A 战争功能（宇宙 3D 页）
 1) 页面 DOM/脚本里不再有 开火/击落/无人机/炸弹 这类词（扫 innerHTML + 全部 script 文本）
 2) `__uni3d.fire` 不存在，`__uni3d.enemies` 恒为空
 3) 任务列表里没有「击落」那一条，只剩 scan/collect/warp
 4) 按 X 不产生任何击杀（stats 里 kills 字段已删；按 X 前后 stats 完全一致）
 5) HUD 里「击落 / 存档」只剩「存档」
B 游戏系统（自己的世界）
 6) 模板只有收集类，`war_allowed=false`
 7) 建游戏要登录（401）
 8) 游戏挂在 world_id 上：A 世界建的，用 B 世界查不到（世界隔离）
 9) 名字里带「击落/开火」等战争词直接拒（400 war_not_allowed）
 10) 别人不能删我的游戏（403 forbidden），本人可以（ok）
 11) 提交成绩累加 plays / best_score，排行榜每人只留最好一局
 12) 越界分数被拒（score_out_of_range）
 13) 页面 hud/games.html：列表渲染出真实游戏数、点开能进「开始」态、画布真的画了东西
 14) 全程无 JS 报错
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8037"
USER, PWD = "r227demo", "r227-demo-pass"
USER2, PWD2 = "r227other", "r227-other-pass"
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


PROBE = """() => {
  const U = window.__uni3d || {};
  const txt = document.documentElement.innerHTML;
  const stats0 = U.stats ? JSON.parse(JSON.stringify(U.stats())) : {};
  return {
    warWords: ['开火','击落','无人机','炸弹','战斗'].filter(w => txt.indexOf(w) >= 0),
    hasFire: typeof U.fire === 'function',
    enemies: (U.enemies || []).length,
    missions: (U.missions ? U.missions() : []).map(m => m.id),
    stats: stats0,
    hudSave: (document.querySelector('.panel .row:last-child') || {}).textContent || '',
    killRow: txt.indexOf('击落 / 存档') >= 0,
  };
}"""


def main():
    token = login(USER, PWD)
    token2 = login(USER2, PWD2)

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r227") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        # ---------- A 战争功能已移除 ----------
        pg.goto(f"{BASE}/hud/universe3d.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.__uni3d.targets().length > 0", timeout=90000)
        pg.wait_for_timeout(3500)
        a = pg.evaluate(PROBE)
        say(not a["warWords"], "宇宙 3D 页里不再出现 开火/击落/无人机/炸弹/战斗 这些词",
            f"残留 = {a['warWords']}")
        say(not a["hasFire"] and a["enemies"] == 0,
            "没有开火能力、也没有敌人实体",
            f"__uni3d.fire = {a['hasFire']}，enemies = {a['enemies']}")
        say(sorted(a["missions"]) == ["collect", "scan", "warp"],
            "任务只剩扫描/采集/曲跃迁（「击落 1 架无人机」已删）", str(a["missions"]))
        say("kills" not in a["stats"] and not a["killRow"],
            "数据里没有 kills 字段，HUD 里没有「击落 / 存档」",
            f"stats keys = {sorted(a['stats'].keys())}")

        pg.keyboard.press("KeyX")
        pg.wait_for_timeout(600)
        b = pg.evaluate(PROBE)
        say(a["stats"] == b["stats"], "按 X 什么都没发生（统计前后完全一致）",
            f"{a['stats']} → {b['stats']}")
        s.shot("a-universe-no-war")

        # ---------- B 游戏系统 ----------
        st, kinds = raw("/api/games/kinds")
        only_collect = [k["kind"] for k in (kinds.get("items") or [])] == ["collect"]
        say(st == 200 and kinds.get("war_allowed") is False and only_collect,
            "模板只有收集类，接口明示 war_allowed=false",
            f"kinds = {[k['kind'] for k in kinds.get('items', [])]}")

        st, j = raw("/api/games", {"world_id": "w1", "name": "x", "kind": "collect"})
        say(st == 401, "未登录不能往世界里建游戏", f"{st} {j.get('detail')}")

        # 用真实世界做隔离判据（页面下拉里也是这些 id，脚本直接塞一个假 id 进去
        # 只会把 select 的 value 变成 ''，读回来是「全部世界」——那是测试自己的 bug）
        st, wl = raw("/api/worlds?limit=50", token=token)
        worlds = wl if isinstance(wl, list) else (wl.get("items") or [])
        ids = [w.get("world_id") for w in worlds if w.get("world_id")]
        world_a = ids[0] if ids else "r227-world-a"
        world_b = ids[1] if len(ids) > 1 else "r227-world-b"
        name = "夜航拾星 R227"
        st, g = raw("/api/games", {"world_id": world_a, "name": name, "kind": "collect"}, token)
        say(st == 200 and g.get("gid", "").startswith("g_"),
            "登录后能在自己的世界里建游戏", f"{st} gid={g.get('gid')}")
        gid = g["gid"]

        st, la = raw(f"/api/games?world_id={world_a}", token=token)
        st2, lb = raw(f"/api/games?world_id={world_b}", token=token)
        say(any(x["gid"] == gid for x in la.get("items", [])) and
            all(x["gid"] != gid for x in lb.get("items", [])),
            "游戏挂在 world_id 上：A 世界查得到，B 世界查不到",
            f"A={len(la.get('items', []))} 个 / B={len(lb.get('items', []))} 个")

        st, bad = raw("/api/games", {"world_id": world_a, "name": "击落无人机大赛", "kind": "collect"}, token)
        say(st == 400 and bad.get("detail") == "war_not_allowed",
            "名字里带战争词直接拒（做了也不许叫战争名）", f"{st} {bad.get('detail')}")

        st, _ = raw(f"/api/games/{gid}", token=token2, method="DELETE")
        say(st == 403, "别人删不掉我的游戏", f"{st}")

        st, r1 = raw(f"/api/games/{gid}/score", {"score": 12, "duration_ms": 30000}, token)
        st2, r2 = raw(f"/api/games/{gid}/score", {"score": 30, "duration_ms": 30000}, token)
        st3, r3 = raw(f"/api/games/{gid}/score", {"score": 5, "duration_ms": 30000}, token2)
        say(st == 200 and r2["best_score"] == 30 and r2["plays"] == 2 and r2["personal_best"] == 30,
            "成绩累加 plays / best_score，personal_best 只取本人最好",
            f"best={r2['best_score']} plays={r2['plays']} mine={r2['personal_best']}")
        st, board = raw(f"/api/games/{gid}/scores?limit=10")
        rows = board.get("items", [])
        say(len(rows) == 2 and rows[0]["score"] == 30 and rows[1]["score"] == 5 and
            all(r["runs"] for r in rows),
            "排行榜每人只留最好一局（两个玩家两条，按分排序）",
            " / ".join(f"#{r['rank']} u{r['user_id']}={r['score']}({r['runs']}局)" for r in rows))

        st, _ = raw(f"/api/games/{gid}/score", {"score": 999999, "duration_ms": 1000}, token)
        say(st == 400, "越界分数被拒（不许前端塞离谱分上排行榜）", f"{st}")

        # ---------- 页面 ----------
        pg.goto(f"{BASE}/hud/games.html", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__wbgames && window.__wbgames.worlds().length > 0", timeout=60000)
        pg.wait_for_timeout(1500)
        stt = pg.evaluate("() => window.__wbgames.state()")
        # 页面默认落在世界列表的第一个世界；把当前世界切到 A 再选游戏
        pg.evaluate("(w) => { const s = document.getElementById('worldSel'); s.value = w; s.dispatchEvent(new Event('change')); }", world_a)
        pg.wait_for_timeout(1200)
        pg.evaluate("(gid) => window.__wbgames.pick(gid)", gid)
        pg.wait_for_timeout(1200)
        cur = pg.evaluate("() => window.__wbgames.state()")
        listN = pg.evaluate("() => document.querySelectorAll('#gameList .gitem').length")
        bodyText = pg.evaluate("() => document.body.innerText")
        say(cur["gid"] == gid and listN >= 1 and cur["world"] == world_a,
            "游戏页列出的是真实游戏（点开后选中态正确）",
            f"世界={cur['world']}（期望 {world_a}），列表 {listN} 条，当前游戏 {cur['gid']}")
        say("开始" in bodyText and "排行榜" in bodyText,
            "页面给了「开始」与排行榜，不是空壳", f"length(bodyText)={len(bodyText)}")
        s.shot("b-games-list")

        pg.evaluate("() => document.getElementById('ovBtn').click()")
        pg.wait_for_timeout(1500)
        pg.keyboard.down("ArrowRight")
        pg.wait_for_timeout(900)
        pg.keyboard.up("ArrowRight")
        pg.wait_for_timeout(600)
        run = pg.evaluate("() => window.__wbgames.state()")
        painted = pg.evaluate("""() => {
          const cv = document.getElementById('cv');
          const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
          let n = 0;
          for (let i = 3; i < d.length; i += 4) if (d[i] > 8) n++;
          return +(n / (cv.width * cv.height)).toFixed(4);
        }""")
        say(run["running"] is True and painted > 0.002,
            "点「开始」真的进局：画布上画出了网格/星尘/玩家（非背景像素占比）",
            f"running={run['running']}，非背景像素 {painted * 100:.1f}%")
        s.shot("c-games-playing")

        st, _ = raw(f"/api/games/{gid}", token=token, method="DELETE")
        say(st == 200, "本人可以删掉自己的游戏", f"{st}")
        s.shot("d-games-after-delete")

        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r227-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
