# -*- coding: utf-8 -*-
r"""R231 取证：角色分工（验证者 / 观察者）与名单变更的生效点。

三个实例（跑前清库重起，账号固定）：
  A = 127.0.0.1:8041   B = 127.0.0.1:8042   C = 127.0.0.1:8043

判据
----
1) 新节点 C 以观察者身份入网：三端算出的验证者名单一致（n=2，C 不算验证者）
2) 观察者不出块：C 的 /seal 被拒 403 not_a_validator
3) 观察者登记门牌号 → 排队（queued），且状态表不脏（verify 通过）
4) 名单变更生效点：升为验证者后，三端名单一致（n=3）、排期从 #head+1 起一致
5) 角色不一致要看得见：C 自报验证者、A 仍记观察者时 /peers 报 role_mismatch
6) 三节点轮转：连续三块 proposer 严格按 schedule，C 也能轮到并出块
7) 观察者排队的交易在它成为验证者、轮到自己时随块上链
8) 三端整链校验通过、三端同高同头
9) 页面：观察者链页「本机角色·只同步不出块」+ 出块禁用；节点页角色与「从 #h 起生效」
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


def sync_all(nodes):
    for base, tok, _ in nodes:
        sync(base, tok)


def head(base, token):
    return call(base, "/api/chain/node/info", None, token)[1]


def turn(base, token):
    return call(base, "/api/chain/validators", None, token)[1]


def verify(base, token):
    return call(base, "/api/chain/verify", None, token)[1]


def ids_of(base, token):
    return [v["node_id"] for v in turn(base, token)["validators"]]


def main():
    ta = login(A, "r231a", "r231-pass-a")
    tb = login(B, "r231b", "r231-pass-b")
    tc = login(C, "r231c", "r231-pass-c")
    nodes = [(A, ta, "A"), (B, tb, "B"), (C, tc, "C")]
    tok = {A: ta, B: tb, C: tc}
    name = {A: "A", B: "B", C: "C"}

    # ---------- 1 拓扑：A↔B、A↔C、B↔C（全互联，名单才可能一致）----------
    call(C, "/api/chain/node/role", {"role": "observer"}, tc)      # C 先自认观察者
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(A, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": B}, tb)
    ia = call(A, "/api/chain/peers", None, ta)[1]
    c_row = [x for x in ia["items"] if x["peer_role"] == "observer" or x["role"] == "observer"]
    say(len(ia["items"]) == 2 and len(c_row) == 1,
        "A 按对端自报把 C 记成观察者（角色随 node/info 一起过来）",
        [(x["name"], x["role"]) for x in ia["items"]])

    l2 = [ids_of(b, t) for b, t, _ in nodes]
    say(len(l2[0]) == 2 and l2[0] == l2[1] == l2[2],
        "三端验证者名单一致（n=2，观察者 C 不算验证者）", f"{l2[0]}")

    # ---------- 2 观察者不出块 ----------
    st, r = seal(C, tc)
    d = r.get("detail") if isinstance(r.get("detail"), dict) else {}
    say(st == 403 and d.get("self_role") == "observer",
        "观察者的 /seal 被拒：403 not_a_validator", f"{st} {d.get('self_role')}")
    say(turn(C, tc)["my_turn"] is False and turn(C, tc)["self_role"] == "observer",
        "观察者的轮次信息里 my_turn=false、self_role=observer", "ok")

    # ---------- 3 观察者登记 → 排队且状态表不脏 ----------
    st, q = addr(C, tc, "cq", 1)
    vc = verify(C, tc)
    say(q.get("queued") is True and q.get("height") is None,
        "观察者登记门牌号 → 排队（queued，未上链）", f"queued={q.get('queued')}")
    say(vc.get("ok") is True, "排队的门牌号不写状态表，观察者本机整链校验仍通过",
        f"ok={vc.get('ok')}")

    # ---------- 页面（观察者态）----------
    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r231") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))

        pg.goto(f"{C}/hud/chain3d.html?token={tc}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        ctxt = pg.evaluate("() => document.getElementById('panel').innerText")
        cdis = pg.evaluate("() => { const b = document.getElementById('btnSeal'); return b ? b.disabled : null; }")
        say("观察者 · 只同步不出块" in ctxt and cdis is True,
            "观察者链页写明「只同步不出块」，出块按钮禁用", f"disabled={cdis}")
        s.shot("a-observer-chain")

        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1200)
        atxt = pg.evaluate("() => document.getElementById('panel').innerText")
        say("本机角色" in atxt and "观察者" in atxt and "2 个验证者" in atxt,
            "验证者节点页：本机角色 + 对端角色（C 观察者）+ 2 个验证者",
            " | ".join(x for x in atxt.split("\n") if "验证者" in x or "角色" in x)[:110])
        s.shot("b-nodes-roles")

        # ---------- 4 先出 #1（两名验证者之一）----------
        ids2 = ids_of(A, ta)
        first = A if head(A, ta)["node_id"] == ids2[0] else B
        st, r = addr(first, tok[first], "f1", 1)
        say(st == 200 and r.get("height") == 1,
            f"轮到 {name[first]} 出 #1（观察者不参与轮转，名单仍是 2 人）", f"高度={r.get('height')}")
        sync_all(nodes)
        hs = {name[b]: head(b, t)["height"] for b, t, _ in nodes}
        say(len(set(hs.values())) == 1, "三端同高（含观察者）", hs)

        # ---------- 5 角色不一致要看得见 ----------
        call(C, "/api/chain/node/role", {"role": "validator"}, tc)
        pa = call(A, "/api/chain/peers", None, ta)[1]
        mism = [x for x in pa["items"] if x.get("role_mismatch")]
        say(len(mism) == 1 and mism[0]["peer_role"] == "validator" and mism[0]["role"] == "observer",
            "C 自报升为验证者、A 还没改：对端列表标出 role_mismatch（不偷偷跟随）",
            [(x["name"], x["role"], x["peer_role"]) for x in mism])

        # ---------- 6 三端确认后名单一致、生效点一致 ----------
        call(A, "/api/chain/peer/role", {"peer_id": head(C, tc)["node_id"], "role": "validator"}, ta)
        call(B, "/api/chain/peer/role", {"peer_id": head(C, tc)["node_id"], "role": "validator"}, tb)
        t3 = [turn(b, t) for b, t, _ in nodes]
        l3 = [[v["node_id"] for v in x["validators"]] for x in t3]
        say(len(l3[0]) == 3 and l3[0] == l3[1] == l3[2],
            "升为验证者后三端名单一致（n=3）", f"{l3[0]}")
        say(len({x["effective_from"] for x in t3}) == 1
            and all(x["expected_proposer"] == t3[0]["expected_proposer"] for x in t3),
            "三端「下一块该谁出」与生效点（#head+1）一致",
            f"#{t3[0]['next_height']} -> {t3[0]['expected_proposer']}")

        # ---------- 7 三节点轮转，C 也要轮到 ----------
        ids = l3[0]
        by_id = {head(b, t)["node_id"]: (b, t) for b, t, _ in nodes}
        h0 = head(A, ta)["height"]
        for h in range(h0 + 1, h0 + 4):
            cur_id = ids[(h - 1) % len(ids)]
            cbase, ctok = by_id[cur_id]
            sync_all(nodes)
            st, r = addr(cbase, ctok, "h" + str(h), h)
            reported = r.get("height")
            sync_all(nodes)
            hs = {head(b, t)["height"] for b, t, _ in nodes}
            hashes = {head(b, t)["head_hash"] for b, t, _ in nodes}
            say(st == 200 and reported == h and hs == {h} and len(hashes) == 1,
                f"#{h} 轮到 {name[cbase]}：出块成功，三端同高同头",
                f"#{reported} 高度={sorted(hs)}")

        blocks = call(A, "/api/chain/blocks?limit=50")[1].get("items", [])
        prop = sorted([(b["height"], b["proposer"]) for b in blocks], key=lambda x: x[0])
        ok_rot = all(p == ids[(h - 1) % len(ids)] for h, p in prop)
        say(ok_rot and len({p for _, p in prop}) == 3,
            "已出的每一块 proposer 都落在三节点 schedule 上（C 也出过块）",
            " / ".join(f"#{h}->{p[:9]}" for h, p in prop))

        # ---------- 观察者排队的交易在 C 的轮次上链 ----------
        c_addr = call(C, "/api/chain/address/cq1@wb", None, tc)[1]
        c_txs = [x for x in (c_addr.get("txs") or []) if x.get("height")]
        say(bool(c_txs), "观察者时期排队的门牌号已随 C 的块上链",
            f"txs={c_txs[:2]}")

        # ---------- 8 三端校验 ----------
        vs = {name[b]: verify(b, t).get("ok") for b, t, _ in nodes}
        say(all(vs.values()), "三端整链校验都通过", vs)

        # ---------- 页面（验证者态）----------
        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1200)
        a2 = pg.evaluate("() => document.getElementById('panel').innerText")
        say("3 个验证者" in a2 and "起按 node_id 轮转" in a2,
            "节点页显示「3 个验证者 · 从 #h 起按 node_id 轮转」（生效点写清楚）",
            " | ".join(x for x in a2.split("\n") if "验证者" in x)[:110])
        s.shot("c-nodes-three")

        st1 = pg.evaluate("() => window.WBCHAIN.state()")
        say(st1["turn"]["n"] == 3, "前端 hook 也看到 n=3", f"n={st1['turn']['n']}")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r231-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
