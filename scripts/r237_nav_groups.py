# -*- coding: utf-8 -*-
r"""R237 取证：左侧「其他页面」从 21 条平铺改成三组两列；根路径直接落到「我自己的世界」。

用户原话（两张截图，左侧栏被红框圈住）：
  1)「左侧红框里边是不是要调整下，太乱了」
  2)「默认情况下是不是应该直接在我自己的世界里」
  3)「这个是不是没啥用」

判据：
  1) `/` 是 307 → /hud/universe3d.html?enter=1（默认落点不再停在卡片首页）
  2) 跟随后世界真落到了地表（surface.active === true），不是停星图上
  3) 主菜单 5 项，第一项是「我的世界」，且在宇宙页上高亮的是它（不是「首页」）
  4) 更多入口三组：世界 / 创作 / 业务与系统，共 20 条，无重名
  5) 组内是两列（同组内相邻两个入口 y 相同、宽度相等）
  6) 「其他页面」整块不再压住底栏（morebox 底 <= 状态栏顶），且总高 <= 视口 45%
  7) 从别的页点「我的世界」真的能进世界
  8) 全程无 JS 报错
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

BASE = "http://127.0.0.1:8037"
USER, PWD = "r237demo", "r237-demo-pass"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode())


NAVSTATE = """() => {
  const rect = (el) => { const r = el.getBoundingClientRect();
    return {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)}; };
  const nav = document.getElementById('hudNav');
  const items = [...nav.querySelectorAll('a.item')].map(a => ({
    t: a.innerText.trim(), on: a.classList.contains('on'), r: rect(a) }));
  const groups = [...nav.querySelectorAll('.morebox > b')].map(b => b.innerText.trim());
  const blocks = [...nav.querySelectorAll('.morebox > .grp')].map(g => {
    const as = [...g.querySelectorAll('a')];
    return { n: as.length, links: as.map(a => a.innerText.trim()),
             rects: as.map(a => rect(a)) };
  });
  const mb = nav.querySelector('.morebox');
  const bar = document.getElementById('wbStatus');
  const more = mb ? rect(mb) : null;
  return { items, groups, blocks,
           more, moreH: mb ? Math.round(mb.scrollHeight) : null,
           bar: bar ? rect(bar) : null, vh: innerHeight,
           onLabel: (nav.querySelector('a.item.on') || {}).innerText || '' };
}"""


def main():
    try:
        post("/api/auth/register", {"username": USER, "password": PWD})
    except Exception:
        pass
    token = post("/api/auth/login", {"username": USER, "password": PWD})["token"]

    from wb_shot import wb_session

    # 判据 1：根路径 307
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    op = urllib.request.build_opener(NoRedirect)
    try:
        op.open(BASE + "/", timeout=20)
        code, loc = 200, ""
    except urllib.error.HTTPError as e:
        code, loc = e.code, e.headers.get("Location", "")
    say(code == 307 and "universe3d.html?enter=1" in loc,
        "根路径直接跳「我自己的世界」", {"status": code, "location": loc})

    with wb_session(width=1500, height=1000, tag="r237") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        # 判据 2：跟随后落到自己世界的地表
        pg.goto(f"{BASE}/?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__uni3d && window.__uni3d.ready === true", timeout=90000)
        pg.wait_for_timeout(8000)
        surf = pg.evaluate("() => window.__uni3d.surface()")
        say(surf.get("active") is True, "打开即落到自己的世界地表（不是停星图）",
            {"active": surf.get("active"), "mode": surf.get("mode"), "buildings": surf.get("buildings")})
        nav = pg.evaluate(NAVSTATE)
        say(len(nav["items"]) == 5 and nav["items"][0]["t"] == "我的世界",
            "主菜单 5 项，第一项「我的世界」", [i["t"] for i in nav["items"]])
        say(nav["onLabel"].strip() == "我的世界", "高亮落在「我的世界」而不是「首页」", nav["onLabel"])
        s.shot("a-my-world")

        # 判据 4/5/6：在普通页量左侧栏
        pg.goto(f"{BASE}/hud/crm.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_timeout(1200)
        nav = pg.evaluate(NAVSTATE)
        say(nav["groups"] == ["世界", "创作", "业务与系统"],
            "更多入口按三组收（世界/创作/业务与系统）", nav["groups"])
        total = sum(b["n"] for b in nav["blocks"])
        names = [x for b in nav["blocks"] for x in b["links"]]
        say(total == 20 and len(set(names)) == 20,
            "共 20 条入口且无重名（星图 3D 已并入主菜单）", {"count": total, "names": names})

        two_col = []
        for b in nav["blocks"]:
            rs = b["rects"]
            pair_ok = all(rs[i]["y"] == rs[i + 1]["y"] and rs[i]["w"] == rs[i + 1]["w"]
                          for i in range(0, len(rs) - 1, 2))
            two_col.append({"group": b["n"], "pair": pair_ok,
                            "w": rs[0]["w"] if rs else 0})
        say(all(c["pair"] for c in two_col), "组内是真的两列（同一行两个入口同高同宽）", two_col)

        gap = (nav["bar"]["y"] - (nav["more"]["y"] + nav["more"]["h"])) if nav["bar"] else -999
        say(gap >= 0, "「其他页面」不再压住底部状态栏", {"gap_px": gap,
                                                 "more": nav["more"], "bar": nav["bar"]})
        say(nav["moreH"] <= nav["vh"] * 0.45, "整块高度回到一屏的 45% 以内",
            {"scrollH": nav["moreH"], "vh": nav["vh"]})
        s.shot("b-nav-groups")

        # 判据 7：从别的页点「我的世界」能进世界
        pg.locator("#hudNav a.item").first.click()
        pg.wait_for_timeout(2500)
        url = pg.url
        landed = "/hud/universe3d.html" in url and "enter=1" in url
        say(landed, "点「我的世界」从别的页进得去世界", url)

        say(not errs, "全程无 JS 报错", str(errs[:2]))

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "screenshots" / "r237-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
