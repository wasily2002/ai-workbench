# -*- coding: utf-8 -*-
r"""R239 取证：出块探测不再被「只连不答」的对端拖死 + 观察者能一键提复权。

两条未决收口：
  1)「hung 但端口在听的节点会一直占轮次」：它不报错也不回包，旧实现每次出块先干等 4 s，
     有几台就等几个 4 s（`_peer_heights` 串行 + 接管探测再串行一遍）。
  2)「被降级节点无自动复权」：界面只有「提议降为观察者」，被降下去的那台没有入口走回来。

判据：
  1) 把 B 换成「端口在听、一个字节都不回」之后，A 的 `POST /api/chain/seal` 仍在 2.5 s 内返回
     （旧实现同一场景 = 8 s 起）
  2) 该场景下链照常前进：轮到 B 的块由 A 接管，override.reason ∈ {peer_unreachable, unreachable}
  3) 复权提案的前置校验：未知节点 404 unknown_node、已经是验证者的 400 not_an_observer
  4) 治理把 B 降为观察者后：`/api/chain/liveness` 的 observers 里出现 B，B 出块 403 not_a_validator
  5) 一键复权：`/api/chain/gov/promote` 用「全部验证者」算 quorum，过半后到高度落地，B 回到验证者并能出块
  6) 节点页有「观察者」段与「提议升回验证者」按钮
  7) 全程无 JS 报错
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

A, B = "http://127.0.0.1:8041", "http://127.0.0.1:8042"
WS = "D:\\wbshots\\r239A", "D:\\wbshots\\r239B"
OUT, ok_all = [], True
PROCS = []

BLACKHOLE = r"""
import socket, sys, time
port = int(sys.argv[1])
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port)); s.listen(64)
held = []
while True:
    c, _ = s.accept()
    held.append(c)      # 接住连接，一个字节都不回：端口在听、进程装死
"""


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def call(base, path, body=None, token=None, timeout=40):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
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


def kill_port(port):
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction "
                    f"SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess "
                    f"-Force -ErrorAction SilentlyContinue }}"], capture_output=True, timeout=60)


def start(port, ws, errfile):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8",
               WORKBENCH_WORKSPACE=ws, WB_CHUNKVEC="0", ALLOW_X_USER_ID="true")
    p = subprocess.Popen([PY, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                         cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
                         stderr=open(errfile, "w", encoding="utf-8"))
    PROCS.append(p)
    for _ in range(40):
        if call(f"http://127.0.0.1:{port}", "/api/health", timeout=3)[0] == 200:
            return p
        time.sleep(2)
    raise RuntimeError(f"port {port} 没起来")


def blackhole(port):
    p = subprocess.Popen([PY, "-c", BLACKHOLE, str(port)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    PROCS.append(p)
    time.sleep(1.5)
    return p


def main():
    for port, ws, tag in ((8041, WS[0], "A"), (8042, WS[1], "B")):
        kill_port(port)
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"if (Test-Path '{ws}') {{ Remove-Item -Recurse -Force '{ws}' }}"],
                       capture_output=True, timeout=120)
        start(port, ws, f"D:\\wbshots\\r239{tag}.err.log")

    ta = login(A, "r239a", "r239-pass-a")
    tb = login(B, "r239b", "r239-pass-b")
    call(A, "/api/chain/peer/add", {"url": B, "peer_token": tb, "self_url": A}, ta)
    call(B, "/api/chain/peer/add", {"url": A, "peer_token": ta, "self_url": B}, tb)
    call(A, "/api/chain/sync", {}, ta)
    call(B, "/api/chain/sync", {}, tb)
    ida = call(A, "/api/chain/node/info")[1]["node_id"]
    idb = call(B, "/api/chain/node/info")[1]["node_id"]
    say(sorted(v["node_id"] for v in call(A, "/api/chain/validators")[1]["validators"]) ==
        sorted([ida, idb]), "拓扑：A、B 两个验证者", [ida[:10], idb[:10]])

    # ---------- 1 把 B 换成黑洞：端口在听、不回包 ----------
    kill_port(8042)
    time.sleep(1)
    blackhole(8042)
    t0 = time.time()
    st, r = call("http://127.0.0.1:8042", "/api/chain/node/info", timeout=8)
    probe_cost = round(time.time() - t0, 2)
    say(st == 0, "黑洞对端确实在听端口但一个字节都不回（客户端只能等到超时）",
        {"status": st, "cost_s": probe_cost})

    # ---------- 2 出块接口不再被它拖死 ----------
    # 出块要真出块：每轮先在 A 塞一笔备案交易（seal=False 只进内存池），再让 A 试着出块。
    # 预期节点轮到 B 时，A 作为接替候选接管这一块 —— 这条路径每轮都要探 B 一次。
    durs, heights, overs = [], [], []
    for i in range(6):
        call(A, "/api/chain/tx", {"kind": "compliance_filing",
                                  "payload": {"service_name": f"r239-hung-{i}"},
                                  "seal": False}, ta)
        t0 = time.time()
        st, r = call(A, "/api/chain/seal", {}, ta)
        durs.append(round(time.time() - t0, 2))
        if r.get("override"):
            overs.append(r["override"])
        if r.get("height"):
            heights.append(r["height"])
        call(A, "/api/chain/sync", {}, ta)
    worst = max(durs)
    say(worst < 2.5, "有 hung 对端时出块仍在 2.5 s 内返回（旧实现单次探 4 s、一块里探两遍 = 8 s 起）",
        {"per_call_s": durs, "worst_s": worst})
    say(len(heights) >= 3 and max(heights) > min(heights),
        "该场景下链照常前进", {"heights": heights})
    say(any(o.get("expected") == idb for o in overs),
        "轮到 B 的块由 A 接管（expected=B）",
        [(o.get("expected", "")[:10], o.get("reason")) for o in overs[:3]])

    # ---------- 3 B 复活，做一次「降级 → 复权」的完整来回 ----------
    kill_port(8042)
    start(8042, WS[1], "D:\\wbshots\\r239B.err.log")
    tb = login(B, "r239b", "r239-pass-b")
    call(B, "/api/chain/peer/add", {"url": A, "peer_token": ta, "self_url": B}, tb)
    for _ in range(4):
        call(A, "/api/chain/sync", {}, ta)
        call(B, "/api/chain/sync", {}, tb)
    say(call(B, "/api/chain/node/info")[1]["height"] > 0, "B 复活并追上了链")

    def expected():
        t = call(A, "/api/chain/liveness")[1].get("takeover") or {}
        return t.get("expected"), t

    def tick(n=1, note="pump"):
        """推进 n 块：先同步，把一笔备案交易塞给「本轮该出块的那台」，再两台都试一次出块。"""
        sealed = 0
        for i in range(n):
            call(A, "/api/chain/sync", {}, ta)
            call(B, "/api/chain/sync", {}, tb)
            base, tk = (B, tb) if expected()[0] == idb else (A, ta)
            call(base, "/api/chain/tx", {"kind": "compliance_filing",
                                         "payload": {"service_name": f"r239-{note}-{i}"},
                                         "seal": False}, tk)
            sealed += (call(A, "/api/chain/seal", {}, ta)[0] == 200)
            sealed += (call(B, "/api/chain/seal", {}, tb)[0] == 200)
        call(A, "/api/chain/sync", {}, ta)
        call(B, "/api/chain/sync", {}, tb)
        return sealed

    def wait_local(pid, base, tk, rounds=12):
        """提案本身是一笔交易，得先落块才在本地 gov 表里出现。"""
        for _ in range(rounds):
            items = call(base, "/api/chain/gov")[1].get("items") or []
            if any(x["proposal_id"] == pid for x in items):
                return True
            tick(1)
        return False

    def settled(pid, rounds=22):
        """把提案推到「投票足数 + 到高度落地」，返回 (是否落地, 提案快照)。"""
        it = None
        for _ in range(rounds):
            items = call(A, "/api/chain/gov")[1].get("items") or []
            it = next((x for x in items if x["proposal_id"] == pid), None)
            if it and it.get("applied_height"):
                return True, it
            tick(1)
        return bool(it and it.get("applied_height")), it

    # 降级：A 提案 B→observer（basis=all，quorum=[A,B]），两边各投一票
    st, p = call(A, "/api/chain/gov/propose", {"target": idb, "value": "observer"}, ta)
    pid = p.get("proposal_id")
    say(st == 200 and bool(pid), "提案提交成（进内存池等出块）", {"status": st})
    say(wait_local(pid, A, ta) and wait_local(pid, B, tb),
        "提案随块同步到两台（B 本地也能看到这份提案）")
    st, r = call(A, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, ta)
    st2, r2 = call(B, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"}, tb)
    say(st == 200 and st2 == 200, "两台各投一票 yes", {"A": st, "B": st2})
    done, it = settled(pid)
    say(done, "提案到高度落地（applied_height 有值）",
        {"apply_height": (it or {}).get("apply_height"),
         "applied_height": (it or {}).get("applied_height"),
         "yes": (it or {}).get("yes"), "threshold": (it or {}).get("threshold")})
    tick(1)
    role_b = call(B, "/api/chain/node/info")[1]["role"]
    say(role_b == "observer", "治理落地后 B 变成观察者", {"role_b": role_b})
    st, r = call(B, "/api/chain/seal", {}, tb)
    say(st == 403, "观察者出块被拒（403）", {"status": st,
                                            "detail": str(r.get("detail"))[:60]})

    lv = call(A, "/api/chain/liveness")[1]
    say(any(o["node_id"] == idb for o in lv.get("observers", [])),
        "liveness 带出 observers 名单（节点页据此给复权按钮）",
        [o["node_id"][:10] for o in lv.get("observers", [])])

    # ---------- 4 页面取证（B 此刻是观察者：节点页应出观察者行 + 复权按钮） ----------
    from wb_shot import wb_session

    def page_snap(tag):
        with wb_session(width=1500, height=1000, tag="r239") as s:
            pg = s.page
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
            pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true",
                                 timeout=90000)
            pg.evaluate("() => window.WBCHAIN.tab('nodes')")
            pg.wait_for_timeout(1800)
            txt = pg.evaluate("() => document.getElementById('panel').innerText")
            hasbtn = pg.evaluate(
                "() => !!document.querySelector('[data-gov-promote]')")
            s.shot(tag)
            return txt, hasbtn, errs

    txt, hasbtn, errs = page_snap("a-observer-promote")
    say("观察者" in txt and hasbtn is True,
        "节点页出「观察者」段与「提议升回验证者」按钮", {"has_btn": hasbtn})
    say(not errs, "全程无 JS 报错", str(errs[:2]))

    # ---------- 5 复权提案的前置校验 ----------
    st, r = call(A, "/api/chain/gov/promote", {"node_id": "nope-not-a-node"}, ta)
    say(st == 404 and (r.get("detail") or {}).get("error") == "unknown_node",
        "对未知节点提复权被拒（unknown_node）", st)
    st, r = call(A, "/api/chain/gov/promote", {"node_id": ida}, ta)
    say(st == 400 and (r.get("detail") or {}).get("error") == "not_an_observer",
        "对已经是验证者的节点提复权被拒（not_an_observer）", st)

    st, pr = call(A, "/api/chain/gov/promote", {"node_id": idb}, ta)
    say(st == 200 and pr.get("quorum") == [ida],
        "复权提案按「全部验证者」算门槛（B 不在 quorum 里，自己不能把自己拉回来）",
        {"status": st, "quorum": [q[:10] for q in (pr.get("quorum") or [])]})
    pid2 = pr.get("proposal_id")
    say(wait_local(pid2, A, ta), "复权提案落块（本地 gov 表可见）")
    call(A, "/api/chain/gov/vote", {"proposal_id": pid2, "vote": "yes"}, ta)
    done2, it2 = settled(pid2)
    say(done2, "复权提案到高度落地", {"applied_height": (it2 or {}).get("applied_height")})
    tick(1)
    role_b2 = call(B, "/api/chain/node/info")[1]["role"]
    vs = [v["node_id"] for v in call(A, "/api/chain/validators")[1]["validators"]]
    say(role_b2 == "validator" and idb in vs,
        "复权落地：B 回到验证者名单", {"role_b": role_b2, "validators": [v[:10] for v in vs]})
    st, r = call(B, "/api/chain/seal", {}, tb)
    say(st == 200 or (st == 403 and "not_your_turn" in str(r)),
        "复权后 B 重新能出块（轮次不对时才是 403 not_your_turn）", {"status": st})

    # ---------- 6 复权落地后的页面（观察者段消失） ----------
    txt2, hasbtn2, errs2 = page_snap("b-promoted")
    say("观察者" not in txt2 or hasbtn2 is False,
        "复权落地后节点页不再有观察者/复权按钮", {"has_btn": hasbtn2})
    say(not errs2, "复权后页面仍无 JS 报错", str(errs2[:2]))

    for p in PROCS:
        try:
            p.terminate()
        except Exception:
            pass
    kill_port(8041)
    kill_port(8042)

    (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "screenshots" / "r239-selftest.txt").write_text(
        "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
    print("\n".join(OUT))
    print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
