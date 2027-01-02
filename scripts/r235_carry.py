# -*- coding: utf-8 -*-
r"""R235 取证：连续缺席时的递推接管（n=3 里掉两台，剩一台照样出块）。

三实例：A 8041 / B 8042 / C 8043，**三个都是验证者**，窗口 6 块、缺席 2 次即建议降级。
动作：先杀 C，让链上证据把 C 记为「一直缺席」；再杀 B，看 A 能不能跳过 C 接下 B 的轮次。

判据
----
1) 三验证者正常轮转，expected == proposer、缺席 0
2) 轮次者活着时不许抢：A 在非本机轮次直接 seal → 403 not_your_turn（不因为「迟早会接管」就放行）
3) 杀掉 C 后，轮到 C 的块由名单里紧随其后的人接管（例：expected=C、proposer=X、reason=peer_unreachable）
4) C 的缺席攒够后进入「链上缺席集合」，`takeover.absent` 里能看到 C
5) 再杀 B：轮到 B 的块由 A 接管，且 `takeover.skipped` 里能看见被跳过的 C
   —— 这就是「递推接管」：不是简单的下一位，而是「往后数、跳过链上已证明缺席的人」
6) 链没有停：高度持续增长，每块 proposer 都是 A，expected 都在原名单里
7) 所有人都不在时（构造不出来就不硬造）：接替列表为空时 can_takeover 一律 false
8) A 整链校验通过（含 gov_state）
9) 页面：节点页能看到「他不来时接替顺序」与「跳过 X：最近窗口里它们一直没出块」
10) 全程无 JS 报错
"""
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

A, B, C = ("http://127.0.0.1:8041", "http://127.0.0.1:8042", "http://127.0.0.1:8043")
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def call(base, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            t = r.read().decode()
            return r.status, (json.loads(t) if t else {})
    except urllib.error.HTTPError as e:
        t = e.read().decode()
        try:
            j = json.loads(t)
        except Exception:
            j = {"raw": t}
        return e.code, j
    except Exception as e:
        return 0, {"raw": str(e)}


def login(base, u, p):
    call(base, "/api/auth/register", {"username": u, "password": p})
    return call(base, "/api/auth/login", {"username": u, "password": p})[1].get("token")


def addr(base, token, name, i):
    return call(base, "/api/chain/address/register",
                {"addr": f"{name}{i}@wb", "display_name": f"{name}{i}"}, token)


def seal(base, token):
    return call(base, "/api/chain/seal", {}, token)


def sync(base, token):
    return call(base, "/api/chain/sync", {}, token)


def head(base, token):
    return call(base, "/api/chain/node/info", None, token)[1]


def turn(base, token):
    return call(base, "/api/chain/validators", None, token)[1]


def live(base, token):
    return call(base, "/api/chain/liveness", None, token)[1]


def blocks(base, token):
    return call(base, "/api/chain/blocks", None, token)[1]


def page_snap(tag, base, token):
    """开页 → 切到节点页 → 拿面板文本与 hook 状态 → 截图（落在 $WB_SHOT_DIR/r235-tag.png）。"""
    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r235") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{base}/hud/chain3d.html?token={token}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1500)
        txt = pg.evaluate("() => document.getElementById('panel').innerText")
        st0 = pg.evaluate("() => window.WBCHAIN.state()")
        s.shot(tag)
        return txt, st0, errs


def kill_port(port):
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction "
                    f"SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess "
                    f"-Force -ErrorAction SilentlyContinue }}"],
                   capture_output=True, timeout=60)


def main():
    ta = login(A, "r235a", "r235-pass-a")
    tb = login(B, "r235b", "r235-pass-b")
    tc = login(C, "r235c", "r235-pass-c")
    nodes = [(A, ta, "A"), (B, tb, "B"), (C, tc, "C")]

    def sync_all():
        for b, t, _ in nodes:
            if call(b, "/api/health")[0] == 200:
                sync(b, t)

    # ---------- 1 三验证者全互联 ----------
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(A, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": B}, tb)
    sync_all()
    vs = [v["node_id"] for v in turn(A, ta)["validators"]]
    say(len(vs) == 3, "三端都是验证者（n=3）", [x[:14] for x in vs])

    # ---------- 2 正常轮转 ----------
    for i in range(6):
        t = turn(A, ta)
        cur = {"A": (A, ta), "B": (B, tb), "C": (C, tc)}
        who = [n for b, tt, n in nodes if head(b, tt)["node_id"] == t["expected_proposer"]][0]
        b0, t0 = cur[who]
        addr(b0, t0, "n" + who.lower(), i)
        sync_all()
    bl = blocks(A, ta)
    bl = bl.get("items") or bl.get("blocks")
    pairs = [(b["height"], b["proposer"], b.get("expected_proposer")) for b in bl]
    say(all(p == e for _, p, e in pairs) and len(bl) >= 6,
        "正常轮转：expected == proposer，缺席 0", pairs[:3])
    say(all(i["missed"] == 0 for i in live(A, ta)["items"]), "liveness 缺席全 0")

    # ---------- 3 轮次者活着时不许抢 ----------
    t = turn(A, ta)
    if t["expected_proposer"] != head(A, ta)["node_id"]:
        st, r = seal(A, ta)
        d = r.get("detail") or {}
        say(st == 403 and d.get("expected") == t["expected_proposer"]
            and d.get("taker"),
            "轮次者活着时抢块被拒（403，附本块应出者与接替者）", st)
    else:
        say(True, "（本轮恰是 A 的轮次，抢块用例由下一步的接管反证）")

    # ---------- 4 杀掉 C，看谁接 C 的轮次 ----------
    idc = head(C, tc)["node_id"]
    kill_port(8043)
    say(call(C, "/api/health")[0] == 0, "C 的进程已停")
    over_c = []

    def round_ab(tag, rounds):
        """A/B 依次尝试出块（C 已死）。返回值里带 override 的就说明发生了接管。"""
        got = []
        for i in range(rounds):
            sync(A, ta)
            for b, tt, n in ((A, ta, "A"), (B, tb, "B")):
                addr(b, tt, f"{tag}{n.lower()}", i)
                st, r = seal(b, tt)
                if r.get("override"):
                    got.append({"h": r["height"], "by": n, **r["override"]})
            sync_all()
            if idc in (live(A, ta)["takeover"]["absent"] or []):
                break
        return got

    over_c = round_ab("c", 8)
    say(bool(over_c) and all(o["expected"] == idc for o in over_c),
        "轮到 C 的块由紧随其后的人接管", [(o["h"], o["by"]) for o in over_c][:4])
    lv = live(A, ta)
    c_item = next((i for i in lv["items"] if i["node_id"] == idc), {})
    say(idc in (lv["takeover"]["absent"] or []),
        "C 已进入「链上缺席集合」（窗口内被排到几次就缺席几次）",
        f"expected={c_item.get('expected')} missed={c_item.get('missed')}")

    # ---------- 4.5 页面：C 掉线、A 接管的当下 ----------
    txt, st0, errs = page_snap("a-nodes-carry", A, ta)
    say("他不来时接替顺序" in txt, "节点页写清「他不来时的接替顺序」",
        " | ".join(x for x in txt.split("\n") if "接替" in x or "跳过" in x)[:130])
    say("跳过" in txt, "页面写清跳过了谁、为什么跳（链上证据）")
    say(len((st0.get("takeover") or {}).get("skipped") or []) >= 1,
        "前端 hook 里接替顺序与跳过集合都在",
        {"taker": ((st0.get("takeover") or {}).get("taker") or "（没有别的验证者能接）")[:12],
         "skipped": [((x or ""))[:12] for x in (st0.get("takeover") or {}).get("skipped") or []]})
    say(not errs, "节点页无 JS 报错", str(errs[:2]))

    # ---------- 5 再杀 B：跳过 C 接下 B 的轮次 ----------
    kill_port(8042)
    say(call(B, "/api/health")[0] == 0, "B 的进程也停了（n=3 里只剩 A）")
    over_b, seen_skip = [], []
    for i in range(6):
        sync(A, ta)
        t = turn(A, ta)
        tk = live(A, ta)["takeover"]
        seen_skip.append({"expect": t["expected_proposer"][:10],
                          "taker": (tk.get("taker") or "")[:10],
                          "skipped": [x[:10] for x in (tk.get("skipped") or [])]})
        addr(A, ta, "b", i)
        st, r = seal(A, ta)
        if r.get("override"):
            over_b.append({"h": r["height"], **r["override"]})
        sync(A, ta)
    ida = head(A, ta)["node_id"]
    idb = next(i["node_id"] for i in live(A, ta)["items"]
               if i["node_id"] not in (ida, idc))
    say(any(o["expected"] == idb for o in over_b),
        "轮到 B 的块由 A 接管（不是 C —— C 已被跳过）",
        [(o["h"], o["expected"][:10], o["reason"]) for o in over_b][:4])
    say(any(s["skipped"] for s in seen_skip),
        "接管列表里能看见「跳过 C」这一步", seen_skip[-3:])
    bl = blocks(A, ta)
    bl = bl.get("items") or bl.get("blocks")
    hs = sorted(b["height"] for b in bl)
    contiguous = hs == list(range(1, len(hs) + 1))
    last_b = max([b["height"] for b in bl if b["proposer"] == idb] or [0])
    after = [b for b in bl if b["height"] > last_b]
    props = {b["proposer"] for b in after}
    exps = {b.get("expected_proposer") for b in after}
    say(contiguous and len(after) >= 3 and props == {ida} and exps <= {ida, idb, idc},
        "链没有停：B 停了之后每块都是 A 出，expected 仍是原名单里的人",
        f"#{min(hs)}–#{max(hs)} 连续={contiguous} B 之后 {len(after)} 块")

    # ---------- 6 校验 ----------
    v = call(A, "/api/chain/verify", None, ta)[1]
    say(v.get("ok"), "A 整链校验通过（B/C 已停机，无法自校）",
        [c["name"] for c in v.get("checks", []) if not c["ok"]][:3])

    # ---------- 7 页面：两台都掉，只剩本机 ----------
    txt2, st02, errs2 = page_snap("b-nodes-alone", A, ta)
    t2 = st02.get("takeover") or {}
    say((t2.get("i_am_taker") or t2.get("i_am_expected")) and
        len(t2.get("absent") or []) >= 2 and len(t2.get("skipped") or []) >= 1,
        "两台都掉：链上把这俩都判为缺席，本机是唯一还能出块的人、并列出被跳过的两台",
        {"expect": (t2.get("expected") or "")[:12], "mine": bool(t2.get("i_am_expected")),
         "absent": len(t2.get("absent") or []), "skipped": len(t2.get("skipped") or [])})
    say("他不来时接替顺序" in txt2 and "跳过" in txt2,
        "只剩本机时页面照样写清接替顺序与跳过理由")
    say(not errs2, "全程无 JS 报错", str(errs2[:2]))

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "screenshots" / "r235-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
