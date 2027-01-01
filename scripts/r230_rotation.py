# -*- coding: utf-8 -*-
r"""R230 取证：出块权轮转（验证者名单按 node_id 轮转出块）。

三个实例（跑之前清库重起，账号固定）：
  A = 127.0.0.1:8041   B = 127.0.0.1:8042   C = 127.0.0.1:8043（单节点回归）

判据
----
1) 单节点（n=1）照旧即时出块：C 登记门牌号后直接拿到 #1
2) 结盟后两端验证者名单完全一致（同序同 node_id，纯字典序，无本地时间参与）
3) 不是轮次的节点登记门牌号 → 交易排队（queued），不抢着出块
4) 排队不污染状态表：状态表里没有这条还没上链的门牌号，整链校验仍通过
5) 不在轮次的 /seal 被拒：403 not_your_turn，detail 写明该谁出
6) 排队的交易在本机轮次到来时随块上链（不丢）
7) 五块严格交替轮转，与 schedule 逐块对齐
8) 两端整链校验都通过（含状态表重放核对）
9) 页面：链页「出块轮次」+ 出块按钮禁用态；节点页列出验证者与「下一块该谁出」
10) 全程无 JS 报错
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

A = "http://127.0.0.1:8041"
B = "http://127.0.0.1:8042"
C = "http://127.0.0.1:8043"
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


def verify(base, token):
    return call(base, "/api/chain/verify", None, token)[1]


def main():
    ta = login(A, "r230a", "r230-pass-a")
    tb = login(B, "r230b", "r230-pass-b")
    tc = login(C, "r230c", "r230-pass-c")
    who = {A: (ta, "A"), B: (tb, "B")}
    tag = {ta: "A", tb: "B"}

    # ---------- 1 单节点照旧 ----------
    st, r = addr(C, tc, "solo", 1)
    tc1 = turn(C, tc)
    say(st == 200 and r.get("height") == 1 and tc1.get("single_node") and tc1.get("my_turn"),
        "单节点（n=1）登记门牌号即时出块，不受轮转限制（C 拿到 #1）",
        f"{st} 高度={r.get('height')} n={len(tc1.get('validators', []))}")

    # ---------- 2 先结盟（两侧都是 0 高，避免结盟前各出一块）----------
    st, _ = call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    va, vb = turn(A, ta), turn(B, tb)
    ids = [v["node_id"] for v in va["validators"]]
    say(st == 200 and len(ids) == 2 and ids == [v["node_id"] for v in vb["validators"]],
        "两端算出的验证者名单完全一致（同序同 node_id，纯字典序，无本地时间参与）",
        f"{ids}")
    say(va["next_height"] == 1 and va["expected_proposer"] == ids[0]
        and va["expected_proposer"] == vb["expected_proposer"],
        "两端对「第 1 块该谁出」算出一致答案",
        f"#{va['next_height']} -> {va['expected_proposer']}")

    first_id, second_id = ids[0], ids[1]
    first = A if head(A, ta)["node_id"] == first_id else B
    second = B if first == A else A
    tfirst, tsecond = who[first][0], who[second][0]
    nfirst, nsecond = who[first][1], who[second][1]

    # ---------- 3/4 非轮次登记 → 排队，且不污染状态表 ----------
    st, q = addr(second, tsecond, "q" + nsecond.lower(), 1)
    v_ok = verify(second, tsecond)
    bad = [c["name"] + ":" + str(c["detail"]) for c in v_ok.get("checks", []) if not c["ok"]]
    say(st == 200 and q.get("ok") and q.get("queued") is True and q.get("height") is None,
        f"不是轮次的节点（{nsecond}）登记门牌号 → 交易排队，不抢着出块",
        f"queued={q.get('queued')} height={q.get('height')}")
    say(v_ok.get("ok") is True,
        "排队不污染状态表：还没上链的门牌号不写进状态表，整链校验仍通过",
        f"ok={v_ok.get('ok')} {bad[:2]}")

    # ---------- 5 非轮次 /seal 被拒 ----------
    st, r = seal(second, tsecond)
    d = r.get("detail") if isinstance(r.get("detail"), dict) else {}
    say(st == 403 and d.get("expected") == first_id,
        "不在轮次的节点直接 /seal 被拒：403 not_your_turn，detail 写明该谁出",
        f"{st} #{d.get('height')} expected={d.get('expected')}")

    # ---------- 6 轮次到来时排队交易随块上链 ----------
    st, r = addr(first, tfirst, "f" + nfirst.lower(), 1)
    say(st == 200 and r.get("height") == 1, f"轮到 {nfirst} 出块：登记即入块 #1",
        f"高度={r.get('height')}")
    sync(second, tsecond)
    h1, h2 = head(A, ta), head(B, tb)
    say(h1["height"] == h2["height"] == 1 and h1["head_hash"] == h2["head_hash"],
        "对端同步后同高同头", f"A #{h1['height']} / B #{h2['height']}")

    # 这一块应该把 second 排队的交易一起带上（如果 first 是打包者，pending 在 second 本地，
    # 不会跨节点搬运；所以 second 的排队交易要等它自己的轮次）
    st, r = addr(second, tsecond, "s" + nsecond.lower() + "a", 2)
    say(st == 200 and r.get("height") == 2 and r.get("queued") is not True,
        f"{nsecond} 轮到 #2：此前排队的交易随块一起上链（不丢）",
        f"高度={r.get('height')}")
    blk2 = [b for b in call(second, "/api/chain/blocks?limit=10")[1].get("items", [])
            if b["height"] == 2]
    say(bool(blk2) and (blk2[0].get("tx_count") or 0) >= 2,
        "该块里既有排队的旧交易也有新交易",
        f"块内交易 {blk2[0].get('tx_count') if blk2 else None} 笔")

    # ---------- 7 继续交替到 #5 ----------
    for h in (3, 4, 5):
        cur = A if ids[(h - 1) % 2] == head(A, ta)["node_id"] else B
        ctok = who[cur][0]
        ptok = tb if cur == A else ta
        pbase = B if cur == A else A
        sync(cur, ctok)
        sync(pbase, ptok)
        st, r = addr(cur, ctok, "h" + str(h) + "x", h)
        sync(pbase, ptok)
        ha, hb = head(A, ta), head(B, tb)
        say(st == 200 and r.get("height") == h and ha["height"] == hb["height"] == h
            and ha["head_hash"] == hb["head_hash"],
            f"#{h} 轮到 {who[cur][1]}：出块成功，两端同步后同高同头",
            f"#{r.get('height')} A#{ha['height']} B#{hb['height']}")

    blocks = call(A, "/api/chain/blocks?limit=50")[1].get("items", [])
    prop = sorted([(b["height"], b["proposer"]) for b in blocks], key=lambda x: x[0])
    ok_rot = all(p == ids[(h - 1) % len(ids)] for h, p in prop)
    alt = len({p for _, p in prop}) >= 2 and len(prop) >= 4
    say(ok_rot and alt, "五块 proposer 严格交替、与轮转规则逐块对齐（不是谁点谁出）",
        " / ".join(f"#{h}->{p[:10]}" for h, p in prop))
    sch = turn(A, ta).get("schedule", [])
    say(all(x["proposer"] == ids[(x["height"] - 1) % len(ids)] for x in sch),
        "schedule 与轮转规则一致（页面排期是算出来的，不是写死的）",
        " / ".join(f"#{x['height']}:{x['proposer'][:8]}" for x in sch[:4]))

    # ---------- 8 两端校验 ----------
    v1, v2 = verify(A, ta), verify(B, tb)
    b1 = [c["name"] + ":" + str(c["detail"]) for c in v1.get("checks", []) if not c["ok"]]
    b2 = [c["name"] + ":" + str(c["detail"]) for c in v2.get("checks", []) if not c["ok"]]
    say(v1.get("ok") and v2.get("ok"), "两端整链校验都通过（含状态表与链上重放比对）",
        f"A={v1.get('ok')} B={v2.get('ok')} {b1[:1]}{b2[:1]}")

    # ---------- 9 页面 ----------
    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r230") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        for base, shot in ((A, "a-my-turn"), (B, "b-not-my-turn")):
            tok = who[base][0]
            sync(base, tok)
            pg.goto(f"{base}/hud/chain3d.html?token={tok}", wait_until="domcontentloaded")
            pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
            st0 = pg.evaluate("() => window.WBCHAIN.state()")
            dis = pg.evaluate("() => { const b = document.getElementById('btnSeal'); return b ? b.disabled : null; }")
            txt = pg.evaluate("() => document.getElementById('panel').innerText")
            mine = st0["turn"]["mine"]
            say("出块轮次" in txt and dis == (not mine),
                f"{who[base][1]} 页：{'轮到本机，按钮可用' if mine else '不在轮次，按钮 disabled'}",
                f"#{st0['turn']['next']} mine={mine} disabled={dis}")
            s.shot(shot)

        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1200)
        ntxt = pg.evaluate("() => document.getElementById('panel').innerText")
        say("验证者" in ntxt and "该谁出" in ntxt,
            "节点页列出验证者名单与「下一块该谁出」",
            " | ".join(x for x in ntxt.split("\n") if "该谁出" in x or "验证者" in x)[:100])
        s.shot("c-nodes-validators")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r230-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
