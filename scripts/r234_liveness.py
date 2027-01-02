# -*- coding: utf-8 -*-
r"""R234 取证：轮次者缺席时由名单里的下一位接管出块 + 缺席进链 + 按活跃名单过半惩戒。

三实例：A 8041 / B 8042 / C 8043（C 观察者）。窗口 6 块、缺席 2 次即建议降级。
关键动作：**把 B 的进程杀掉**，然后看链还能不能往前走。

判据
----
1) 正常阶段：每块的 expected_proposer 就是 proposer，缺席 0
2) B 停掉以后，轮到 B 的块由 A 接管：proposer=A、expected_proposer=B、override_reason=peer_unreachable
3) 接管不越权：接管者固定是名单里紧随轮次者的下一个（A 是 B 的下一个）；C 不是名单里的人，不能接管
4) liveness：B 的缺席次数累计到阈值，`suggest` 里出现 B；最近接管块能在接口里看到
5) 惩戒提案的 quorum 用「近期真出过块的验证者」= [A]（否则 B 的一票会否决「把 B 请出去」）
6) 提案过半 → 到生效高度落地：A 的名单只剩自己，B 在 A 与 C 的记录里都变成观察者
7) 惩戒不绕过治理：没有投票不生效；缺席没到阈值时接口直接拒绝提案
8) A 与 C 整链校验通过（含 gov_state）
9) 页面：节点页有「出块活跃度」、接管提示与惩戒/治理区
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
    except Exception as e:                      # 连不上（进程已杀）也算一种回答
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


def gov(base, token):
    return call(base, "/api/chain/gov", None, token)[1]


def blocks(base, token):
    return call(base, "/api/chain/blocks", None, token)[1]


def kill_port(port):
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction "
                    f"SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess "
                    f"-Force -ErrorAction SilentlyContinue }}"],
                   capture_output=True, timeout=60)


def main():
    ta = login(A, "r234a", "r234-pass-a")
    tb = login(B, "r234b", "r234-pass-b")
    tc = login(C, "r234c", "r234-pass-c")

    # ---------- 1 拓扑 ----------
    call(C, "/api/chain/node/role", {"role": "observer"}, tc)
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(A, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": C, "peer_token": tc, "self_url": B}, tb)
    for bb, tt in ((A, ta), (B, tb), (C, tc)):
        sync(bb, tt)
    ida, idb = head(A, ta)["node_id"], head(B, tb)["node_id"]
    vs = [v["node_id"] for v in turn(A, ta)["validators"]]
    say(vs == sorted([ida, idb]), "三端名单一致（n=2：A、B）", vs)

    # ---------- 2 正常阶段：谁该出谁就出 ----------
    for i in range(4):
        sync(A, ta)
        t = turn(A, ta)
        cur = A if t["expected_proposer"] == ida else B
        ct = ta if cur == A else tb
        addr(cur, ct, "n" + ("a" if cur == A else "b"), i)
        sync(A, ta)
        sync(B, tb)
    bl = blocks(A, ta)["items"] if "items" in blocks(A, ta) else blocks(A, ta)["blocks"]
    pairs = [(b["height"], b["proposer"], b.get("expected_proposer")) for b in bl]
    say(all(p == e for _, p, e in pairs) and len(bl) >= 4,
        "正常阶段每块 expected == proposer（缺席 0）", pairs[:4])
    lv = live(A, ta)
    say(all(i["missed"] == 0 for i in lv["items"]), "liveness 缺席全 0",
        [(i["node_id"][:12], i["expected"], i["produced"], i["missed"]) for i in lv["items"]])

    # ---------- 3 杀掉 B，轮到 B 的块由 A 接管 ----------
    kill_port(8042)
    say(call(B, "/api/health")[0] == 0, "B 的进程已停（探测不到）")
    overrides, sts = [], []
    for i in range(6):
        sync(A, ta)
        addr(A, ta, "k", i)                     # 登记会在非轮次时排队
        st, r = seal(A, ta)
        sts.append(st)
        if r.get("override"):
            overrides.append({"h": r.get("height"), **r["override"]})
        sync(A, ta)
        sync(C, tc)
    say(len(overrides) >= 2 and all(o["expected"] == idb for o in overrides),
        "轮到 B 的块由 A 接管（expected=B、reason=peer_unreachable）",
        [(o["h"], o["reason"]) for o in overrides[:3]])
    tk = live(C, tc)["takeover"]
    say(tk.get("i_am_taker") is False and tk.get("can_takeover") is False,
        "C 不是名单里的人，算出来不能接管（接管者固定是轮次者的下一位）",
        {"taker": (tk.get("taker") or "")[:12], "expected": (tk.get("expected") or "")[:12]})

    # ---------- 4 缺席进链、liveness 出建议 ----------
    lv = live(A, ta)
    b_item = next((i for i in lv["items"] if i["node_id"] == idb), {})
    say(b_item.get("missed", 0) >= lv["miss_limit"] and idb in lv["suggest"],
        "B 的缺席次数到阈值，suggest 里出现 B",
        f"missed={b_item.get('missed')}/{lv['miss_limit']} window={lv['window']}")
    say(bool(lv.get("recent_override")),
        "接管块在 liveness 里可查（链上证据）",
        [(o["height"], o["reason"]) for o in lv.get("recent_override", [])[:3]])

    # ---------- 5 惩戒必须投票：没票不生效 ----------
    st, r = call(A, "/api/chain/gov/penalty", {"node_id": ida}, ta)
    say(st == 400 and (r.get("detail") or {}).get("error") == "not_enough_misses",
        "对没缺席的节点提惩罚被拒（not_enough_misses）", st)
    def land(max_blocks=8):
        """把 A 上排队的交易推上链（A 现在既能出自己的轮次，也能接管 B 的轮次）。"""
        for _ in range(max_blocks):
            sync(A, ta)
            if head(A, ta)["pending"] == 0:
                sync(A, ta)
                return True
            if not head(A, ta)["pending"]:
                return True
            seal(A, ta)
        sync(A, ta)
        return head(A, ta)["pending"] == 0

    st, p = call(A, "/api/chain/gov/penalty", {"node_id": idb}, ta)
    pid = p.get("proposal_id") or ""
    land()
    say(st == 200 and p.get("basis") == "active" and p.get("quorum") == [ida],
        "惩戒提案用活跃名单算门槛（quorum=[A]，B 的一票不能否决把它请出去）",
        f"quorum={[q[:12] for q in (p.get('quorum') or [])]}")
    g = next((x for x in gov(A, ta)["items"] if x["proposal_id"] == pid), {})
    say(g.get("status") == "pending" and g.get("yes", 0) == 0 and
        sorted([v["node_id"] for v in turn(A, ta)["validators"]]) == sorted([ida, idb]),
        "只提案不投票：状态 pending，B 仍是验证者（惩戒不绕过治理）",
        f"status={g.get('status')} yes={g.get('yes')}/{g.get('threshold')}")

    # ---------- 6 投票过半 → 到高度落地 ----------
    call(A, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, ta)
    land()
    for _ in range(3):
        if next((x for x in gov(A, ta)["items"] if x["proposal_id"] == pid), {}).get("status") == "applied":
            break
        addr(A, ta, "f", _)
        land()
    sync(C, tc)
    g = next((x for x in gov(A, ta)["items"] if x["proposal_id"] == pid), {})
    say(g.get("status") == "applied" and g.get("applied_height"),
        "过半后按生效高度落地（applied）", f"apply=#{g.get('apply_height')} applied=#{g.get('applied_height')}")
    say([v["node_id"] for v in turn(A, ta)["validators"]] == [ida],
        "A 的名单只剩自己（B 已被降为观察者）",
        [v["node_id"][:12] for v in turn(A, ta)["validators"]])
    cpeer = call(C, "/api/chain/peers", None, tc)[1]["items"]
    say([x["role"] for x in cpeer if x["peer_id"] == idb] == ["observer"],
        "C 的记录里 B 也变成观察者（被动节点同样落地）",
        [(x["peer_id"][:12], x["role"]) for x in cpeer])

    # ---------- 7 校验 ----------
    okv = {}
    for bb, tt, n in ((A, ta, "A"), (C, tc, "C")):
        v = call(bb, "/api/chain/verify", None, tt)[1]
        okv[n] = v.get("ok")
        if not v.get("ok"):
            say(False, f"{n} 整链校验失败",
                [c["name"] + ":" + str(c["detail"]) for c in v.get("checks", []) if not c["ok"]][:2])
    gv = [c for c in call(A, "/api/chain/verify", None, ta)[1].get("checks", [])
          if c["name"] == "gov_state"]
    say(all(okv.values()), "A 与 C 整链校验通过（B 已停机，无法自校）",
        f"{okv} {gv[0]['detail'] if gv else ''}")
    say(head(A, ta)["height"] == head(C, tc)["height"],
        "C 的高度追上 A（接管块也照样同步过去）",
        f"A=#{head(A, ta)['height']} C=#{head(C, tc)['height']}")

    # ---------- 8 页面 ----------
    # 再制造一份缺席记录，页面上才看得到「提议降为观察者」按钮（B 已出局，用 C 做示范需要它进名单，
    # 这里只验证活跃度区与接管提示的渲染，不真的再惩戒一次）
    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r234") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1500)
        txt = pg.evaluate("() => document.getElementById('panel').innerText")
        st0 = pg.evaluate("() => window.WBCHAIN.state()")
        say("出块活跃度" in txt and "应出" in txt and "实出" in txt,
            "节点页有「出块活跃度」：应出/实出/缺席",
            " | ".join(x for x in txt.split("\n") if "活跃度" in x or "应出" in x)[:110])
        say("最近的接管出块" in txt, "页面写清哪一块是接管出块、为什么接管")
        say("治理（改名单要过半同意）" in txt and "已生效" in txt,
            "治理区仍正常（惩戒走的是同一条治理链路）")
        say(bool(st0.get("liveness")) and (st0.get("takeover") or {}).get("next_height"),
            "前端 hook 能看到活跃度与接管信息",
            {"items": len(st0.get("liveness") or []), "taker": (st0.get("takeover") or {}).get("taker", "")[:12]})
        s.shot("a-nodes-liveness")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r234-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
