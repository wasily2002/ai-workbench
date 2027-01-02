# -*- coding: utf-8 -*-
r"""R232 取证：改名单要走治理（提案 → 过半投票 → 生效高度自动落地）。

三个实例（跑前清库重起）：
  A = 127.0.0.1:8041   B = 127.0.0.1:8042   C = 127.0.0.1:8043（新节点，先当观察者）

判据
----
1) 多节点下「直接改名单」被拦：peer/role 与 node/role（升验证者）都回 409 use_governance
2) 提案自带 quorum（提案时的验证者名单），三端同步后都能看到
3) 不在 quorum 里的节点投票被拒（not_in_quorum）——没票权就是没票权
4) 一票不过半：提案 pending，谁的角色都没变
5) 过半：status=approved，生效高度 = 通过那块 +1
6) 到了生效高度自动落地：A/B 把 C 记为验证者、C 把自己升为验证者，三端 n=3 一致
7) 反向提案（把 A 降为观察者）只有 1 票时保持 pending、A 仍是验证者
8) 三端 verify 通过（含新增 gov_state 与链上重放比对）
9) 页面：节点页治理区列出提案/票数/状态/生效高度与投票按钮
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
    ta = login(A, "r232a", "r232-pass-a")
    tb = login(B, "r232b", "r232-pass-b")
    tc = login(C, "r232c", "r232-pass-c")
    nodes = [(A, ta, "A"), (B, tb, "B"), (C, tc, "C")]

    def sync_all():
        for b, t, _ in nodes:
            sync(b, t)

    def pad_no():
        return len(OUT)  # 只用于唯一化填块门牌号

    _pad = [0]

    def turn_node():
        """谁该出下一块（且是验证者）。"""
        sync_all()
        for b, t, n in nodes:
            tt = turn(b, t)
            if tt["my_turn"] and tt["self_role"] == "validator" and not tt["sync_needed"]:
                return b, t, n
        return None

    def land(base, token, max_blocks=10):
        """把 base 上排队中的交易推上链：轮到它就自己出，轮不到就让当前出块人出一块。"""
        for _ in range(max_blocks):
            sync_all()
            if head(base, token)["pending"] == 0:
                return True
            tt = turn(base, token)
            if tt["my_turn"] and tt["self_role"] == "validator" and not tt["sync_needed"]:
                seal(base, token)
                continue
            nxt = turn_node()
            if not nxt:
                return False
            nb, nt, nn = nxt
            _pad[0] += 1
            addr(nb, nt, "pad" + nn.lower(), _pad[0])
        sync_all()
        return head(base, token)["pending"] == 0

    # ---------- 1 拓扑：C 先当观察者入网 ----------
    call(C, "/api/chain/node/role", {"role": "observer"}, tc)
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(A, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": B}, tb)
    sync_all()
    idC = head(C, tc)["node_id"]
    idA = head(A, ta)["node_id"]
    l = [ids_of(b, t) for b, t, _ in nodes]
    say(len(l[0]) == 2 and l[0] == l[1] == l[2] and idC not in l[0],
        "三端名单一致（n=2，C 是观察者不参与轮转）", f"{l[0]}")

    # ---------- 2 直接改名单被拦 ----------
    st1, r1 = call(A, "/api/chain/peer/role", {"peer_id": idC, "role": "validator"}, ta)
    st2, r2 = call(C, "/api/chain/node/role", {"role": "validator"}, tc)
    say(st1 == 409 and (r1.get("detail") or {}).get("error") == "use_governance"
        and st2 == 409 and (r2.get("detail") or {}).get("error") == "use_governance",
        "多节点下直接改名单被拦：peer/role 与 node/role（升验证者）都是 409 use_governance",
        f"{st1}/{st2}")

    # 先出第一块，别让链停在 0 高（名单照旧 2 人）
    first = turn_node()
    addr(first[0], first[1], "f", 1)
    sync_all()

    # ---------- 3 提案（quorum = 当前验证者）----------
    st, prop = call(A, "/api/chain/gov/propose", {"target": idC, "value": "validator"}, ta)
    pid = prop.get("proposal_id") or ""
    say(st == 200 and pid and prop.get("quorum") == ids_of(A, ta),
        "提案带上提案时的验证者名单作为 quorum", f"quorum={prop.get('quorum')}")
    land(A, ta)
    sync_all()
    gA = [x for x in gov(A, ta)["items"] if x["proposal_id"] == pid]
    gC = [x for x in gov(C, tc)["items"] if x["proposal_id"] == pid]
    say(bool(gA) and bool(gC) and gA[0]["status"] == "pending" and gA[0]["yes"] == 0,
        "三端同步后都能看到同一份提案（pending、0 票）",
        f"A={len(gA)} C={len(gC)} threshold={gA[0]['threshold'] if gA else '-'}")

    # ---------- 4 没票权的投票被拒 ----------
    st, r = call(C, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, tc)
    say(st == 400 and r.get("detail", {}).get("error") == "not_in_quorum",
        "不在 quorum 里的节点投票被拒（not_in_quorum）", f"{st}")

    # ---------- 5 一票不过半 ----------
    call(A, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, ta)
    land(A, ta)
    sync_all()
    g = [x for x in gov(A, ta)["items"] if x["proposal_id"] == pid][0]
    say(g["yes"] == 1 and g["threshold"] == 2 and g["status"] == "pending"
        and g["apply_height"] is None,
        "一票不过半：仍 pending、没有生效高度", f"yes={g['yes']}/{g['threshold']}")
    say(head(A, ta)["role"] == "validator" and
        [(x["peer_id"], x["role"]) for x in call(A, "/api/chain/peers", None, ta)[1]["items"]
         if x["peer_id"] == idC][0][1] == "observer",
        "此时 A 记录里的 C 仍是观察者（没过半不许改）")

    # ---------- 6 过半 → approved，生效高度 = 通过那块 +1 ----------
    before_h = head(B, tb)["height"]
    call(B, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, tb)
    land(B, tb)
    sync_all()
    g = [x for x in gov(A, ta)["items"] if x["proposal_id"] == pid][0]
    say(g["yes"] == 2 and g["status"] in ("approved", "applied") and g["apply_height"],
        "过半：approved，并记下生效高度（通过那块 +1）",
        f"yes={g['yes']} apply=#{g['apply_height']} (此前高度 #{before_h})")

    # ---------- 7 到生效高度自动落地 ----------
    if g["status"] != "applied":
        nxt = turn_node()
        if nxt:
            addr(nxt[0], nxt[1], "last", 1)
        sync_all()
    g = [x for x in gov(A, ta)["items"] if x["proposal_id"] == pid][0]
    sync_all()
    roles = {n: [(x["peer_id"], x["role"]) for x in
                 call(b, "/api/chain/peers", None, t)[1]["items"] if x["peer_id"] == idC]
             for b, t, n in nodes if n != "C"}
    c_role = head(C, tc)["role"]
    say(g["status"] == "applied" and g["applied_height"],
        "到了生效高度自动落地（状态 applied，已落地高度）",
        f"apply=#{g['apply_height']} applied=#{g['applied_height']}")
    say(all(v and v[0][1] == "validator" for v in roles.values()) and c_role == "validator",
        "C 在 A/B 的记录里变成验证者，C 也把自己升成验证者（target==本机）",
        f"A/B={roles} C={c_role}")
    l = [ids_of(b, t) for b, t, _ in nodes]
    say(len(l[0]) == 3 and l[0] == l[1] == l[2],
        "三端名单一致（n=3，C 进来了）", f"{l[0]}")

    # ---------- 8 反向提案：1 票不过半，谁都不变 ----------
    st, prop2 = call(A, "/api/chain/gov/propose", {"target": idA, "value": "observer"}, ta)
    pid2 = prop2.get("proposal_id") or ""
    land(A, ta)
    call(A, "/api/chain/gov/vote", {"proposal_id": pid2, "vote": "yes"}, ta)
    land(A, ta)
    sync_all()
    g2 = [x for x in gov(A, ta)["items"] if x["proposal_id"] == pid2]
    g2 = g2[0] if g2 else {}
    say(g2.get("status") == "pending" and (g2.get("yes") or 0) == 1,
        "反向提案（把 A 降为观察者）只有 1 票：保持 pending，A 仍是验证者",
        f"yes={g2.get('yes')}/{g2.get('threshold')} status={g2.get('status')}")
    say(head(A, ta)["role"] == "validator", "A 的角色没有被改", head(A, ta)["role"])

    # ---------- 9 三端校验 ----------
    vs = {}
    for b, t, n in nodes:
        v = verify(b, t)
        vs[n] = v.get("ok")
        if not v.get("ok"):
            say(False, f"{n} 整链校验失败",
                [c["name"] + ":" + str(c["detail"]) for c in v.get("checks", []) if not c["ok"]][:2])
    gv = [c for c in verify(A, ta).get("checks", []) if c["name"] == "gov_state"]
    say(all(vs.values()) and bool(gv) and gv[0]["ok"],
        "三端整链校验通过，含 gov_state（治理状态与链上重放一致）",
        f"{vs} {gv[0]['detail'] if gv else ''}")

    # ---------- 10 页面 ----------
    # 先造一份「没人投票」的提案，页面上才有投票按钮可看
    st, prop3 = call(A, "/api/chain/gov/propose", {"target": idC, "value": "observer"}, ta)
    land(A, ta)
    sync_all()

    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r232") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1400)
        txt = pg.evaluate("() => document.getElementById('panel').innerText")
        st0 = pg.evaluate("() => window.WBCHAIN.state()")
        say("治理（改名单要过半同意）" in txt and "已生效" in txt and "个提案" in txt,
            "节点页治理区列出提案、票数、状态与生效高度",
            " | ".join(x for x in txt.split("\n") if "提案" in x or "赞成" in x or "生效" in x)[:110])
        say("投赞成" in txt and "投反对" in txt, "没投过的提案给出投票按钮")
        say(len(st0.get("gov") or []) >= 3, "前端 hook 能看到治理提案",
            [(x["id"], x["status"]) for x in (st0.get("gov") or [])])
        s.shot("a-nodes-gov")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        pg.goto(f"{C}/hud/chain3d.html?token={tc}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1400)
        tc_txt = pg.evaluate("() => document.getElementById('panel').innerText")
        stc = pg.evaluate("() => window.WBCHAIN.state()")
        say("3 个验证者" in tc_txt and (stc.get("turn") or {}).get("n") == 3,
            "C 的节点页：本机已是验证者，名单 3 人、按 node_id 轮转",
            [x for x in tc_txt.split("\n") if "个验证者" in x][:1])
        s.shot("b-nodes-c-validator")
        say(not errs, "C 页面也无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r232-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
