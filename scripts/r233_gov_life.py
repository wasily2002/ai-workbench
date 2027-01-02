# -*- coding: utf-8 -*-
r"""R233 取证：治理提案的生命周期——会过期、可撤回、过期/撤回后能重新提。

三个实例（跑前清库重起，`WB_CHAIN_GOV_TTL=4`，让过期在几块内就能看到）：
  A = 127.0.0.1:8041   B = 127.0.0.1:8042   C = 127.0.0.1:8043（先当观察者入网）

判据
----
1) 提案带有 ttl / 过期高度，三端同步后算出来的是同一个数
2) 过了过期高度还没过半 → 自动记 expired，角色没人被动
3) 过期之后再投票 → 400 proposal_closed
4) 同参数重新提案会拿到**新的** proposal_id（nonce = 提案将落入的块高），不被去重挡住
5) 提案人撤回 → status revoked；别人再投票 → 400 proposal_closed
6) 不是提案人撤不了 → 400 not_proposer
7) 撤回后第三次提案，两票过半 → 到高度落地，C 升为验证者、三端 n=3 一致
8) 三端 verify 通过（含 gov_state：过期/撤回也在链上重放里算得出来）
9) 页面：治理区显示「已过期」「已撤回」与「还能投到 #h（剩 N 块）」，提案人能看到「撤回」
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
OUT, ok_all, TTL = [], True, 4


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


def gov(base, token):
    return call(base, "/api/chain/gov", None, token)[1]


def verify(base, token):
    return call(base, "/api/chain/verify", None, token)[1]


def ids_of(base, token):
    return [v["node_id"] for v in turn(base, token)["validators"]]


def main():
    ta = login(A, "r233a", "r233-pass-a")
    tb = login(B, "r233b", "r233-pass-b")
    tc = login(C, "r233c", "r233-pass-c")
    nodes = [(A, ta, "A"), (B, tb, "B"), (C, tc, "C")]
    pad = [0]

    def sync_all():
        for b, t, _ in nodes:
            sync(b, t)

    def turn_node():
        sync_all()
        for b, t, n in nodes:
            tt = turn(b, t)
            if tt["my_turn"] and tt["self_role"] == "validator" and not tt["sync_needed"]:
                return b, t, n
        return None

    def advance(n=1):
        """推进 n 块：轮到谁就让谁登记一个唯一门牌号（纯填块，不影响名单）。"""
        for _ in range(n):
            nxt = turn_node()
            if not nxt:
                return False
            pad[0] += 1
            addr(nxt[0], nxt[1], "r233pad" + nxt[2].lower(), pad[0])
            sync_all()
        return True

    def land(base, token, max_blocks=10):
        for _ in range(max_blocks):
            sync_all()
            if head(base, token)["pending"] == 0:
                return True
            tt = turn(base, token)
            if tt["my_turn"] and tt["self_role"] == "validator" and not tt["sync_needed"]:
                seal(base, token)
                continue
            advance(1)
        sync_all()
        return head(base, token)["pending"] == 0

    def one(pid, base=None, token=None):
        rows = [x for x in gov(base or A, token or ta)["items"] if x["proposal_id"] == pid]
        return rows[0] if rows else {}

    # ---------- 1 拓扑 ----------
    call(C, "/api/chain/node/role", {"role": "observer"}, tc)
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(A, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": B}, tb)
    sync_all()
    idC = head(C, tc)["node_id"]
    say(len(ids_of(A, ta)) == 2 and ids_of(A, ta) == ids_of(B, tb) == ids_of(C, tc),
        "三端名单一致（n=2，C 是观察者）", ids_of(A, ta))
    advance(1)

    # ---------- 2 提案带 ttl / 过期高度 ----------
    st, p1 = call(A, "/api/chain/gov/propose", {"target": idC, "value": "validator"}, ta)
    pid1 = p1.get("proposal_id") or ""
    land(A, ta)
    sync_all()
    g = one(pid1)
    say(st == 200 and g.get("ttl") == TTL and g.get("expires_height") == g.get("created_height") + TTL,
        "提案上链时写下 ttl 与过期高度（created+ttl）",
        f"created=#{g.get('created_height')} ttl={g.get('ttl')} expires=#{g.get('expires_height')}")
    gc = one(pid1, C, tc)
    say(gc.get("expires_height") == g.get("expires_height") and gc.get("ttl") == g.get("ttl"),
        "三端按同一份链算出同一个过期高度", f"C 看到 #{gc.get('expires_height')}")

    # ---------- 3 不投票 → 过期 ----------
    advance(TTL + 1)
    sync_all()
    gA, gB, gC = one(pid1), one(pid1, B, tb), one(pid1, C, tc)
    say(gA.get("status") == gB.get("status") == gC.get("status") == "expired",
        "过了过期高度还没表决 → 记 expired", f"A={gA.get('status')} B={gB.get('status')} C={gC.get('status')}")
    say(head(A, ta)["role"] == "validator" and
        [x["role"] for x in call(A, "/api/chain/peers", None, ta)[1]["items"] if x["peer_id"] == idC][0]
        == "observer", "过期不改变任何人的角色（C 仍是观察者）")

    # ---------- 4 过期后投票被拒 ----------
    st, r = call(A, "/api/chain/gov/vote", {"proposal_id": pid1, "vote": "yes"}, ta)
    say(st == 400 and r.get("detail", {}).get("error") == "proposal_closed",
        "给过期提案投票 → 400 proposal_closed", f"{st} {r.get('detail', {}).get('status')}")

    # ---------- 5 同参数重新提案拿到新 id ----------
    st, p2 = call(A, "/api/chain/gov/propose", {"target": idC, "value": "validator"}, ta)
    pid2 = p2.get("proposal_id") or ""
    land(A, ta)
    sync_all()
    say(st == 200 and pid2 and pid2 != pid1 and not p2.get("existed"),
        "同参数重新提案拿到新的 proposal_id（nonce=将落入的块高）", f"{pid1} → {pid2}")

    # ---------- 6 提案人撤回 ----------
    st, r = call(B, "/api/chain/gov/revoke", {"proposal_id": pid2}, tb)
    say(st == 400 and r.get("detail", {}).get("error") == "not_proposer",
        "不是提案人撤不了 → 400 not_proposer", f"{st}")
    st, r = call(A, "/api/chain/gov/revoke", {"proposal_id": pid2}, ta)
    land(A, ta)
    sync_all()
    g = one(pid2)
    say(st == 200 and g.get("status") == "revoked" and g.get("revoked_height"),
        "提案人撤回 → revoked，并记下撤回高度", f"status={g.get('status')} revoked=#{g.get('revoked_height')}")
    st, r = call(B, "/api/chain/gov/vote", {"proposal_id": pid2, "vote": "yes"}, tb)
    say(st == 400 and r.get("detail", {}).get("error") == "proposal_closed",
        "给撤回的提案投票 → 400 proposal_closed", f"{st}")

    # ---------- 7 第三次提案：两票过半 → 落地 ----------
    st, p3 = call(A, "/api/chain/gov/propose", {"target": idC, "value": "validator"}, ta)
    pid3 = p3.get("proposal_id") or ""
    land(A, ta)
    call(A, "/api/chain/gov/vote", {"proposal_id": pid3, "vote": "yes"}, ta)
    land(A, ta)
    call(B, "/api/chain/gov/vote", {"proposal_id": pid3, "vote": "yes"}, tb)
    land(B, tb)
    sync_all()
    g = one(pid3)
    if g.get("status") != "applied":
        advance(1)
        sync_all()
    g = one(pid3)
    say(pid3 not in (pid1, pid2) and g.get("status") == "applied" and g.get("applied_height"),
        "第三次提案两票过半并按生效高度落地",
        f"apply=#{g.get('apply_height')} applied=#{g.get('applied_height')}")
    say(head(C, tc)["role"] == "validator" and
        [x["role"] for x in call(A, "/api/chain/peers", None, ta)[1]["items"] if x["peer_id"] == idC][0]
        == "validator", "C 升为验证者（它自己与 A 的记录一致）")
    l = [ids_of(b, t) for b, t, _ in nodes]
    say(len(l[0]) == 3 and l[0] == l[1] == l[2], "三端名单一致（n=3）", l[0])

    # ---------- 8 三端校验 ----------
    vs = {}
    for b, t, n in nodes:
        v = verify(b, t)
        vs[n] = v.get("ok")
        if not v.get("ok"):
            say(False, f"{n} 整链校验失败",
                [c["name"] + ":" + str(c["detail"]) for c in v.get("checks", []) if not c["ok"]][:2])
    gv = [c for c in verify(A, ta).get("checks", []) if c["name"] == "gov_state"]
    say(all(vs.values()) and bool(gv) and gv[0]["ok"],
        "三端整链校验通过，含 gov_state（过期/撤回也能从链上重放出来）",
        f"{vs} {gv[0]['detail'] if gv else ''}")

    # ---------- 9 页面 ----------
    st, p4 = call(A, "/api/chain/gov/propose", {"target": idC, "value": "observer"}, ta)
    land(A, ta)
    sync_all()

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r233") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1400)
        txt = pg.evaluate("() => document.getElementById('panel').innerText")
        st0 = pg.evaluate("() => window.WBCHAIN.state()")
        gs = [x["status"] for x in (st0.get("gov") or [])]
        say("已过期" in txt and "已撤回" in txt and "已生效" in txt,
            "治理区把过期/撤回/生效三种终态都写清楚",
            " | ".join(x for x in txt.split("\n") if "过期" in x or "撤回" in x or "生效" in x)[:120])
        say("还能投到" in txt and "剩" in txt, "pending 提案显示「还能投到 #h（剩 N 块）」")
        say("撤回" in txt, "提案人能看到撤回按钮")
        say(gs.count("expired") >= 1 and gs.count("revoked") >= 1 and gs.count("applied") >= 1,
            "前端 hook 的三种终态齐全", gs)
        s.shot("a-nodes-lifecycle")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r233-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
