# -*- coding: utf-8 -*-
r"""R229 取证：联盟链两个真节点互联（不是「登记了两个 id」那种假多节点）。

两个独立的 uvicorn 实例、两套 workspace、两把节点密钥：
  A = http://127.0.0.1:8039（workspace D:\wbshots\r2291）
  B = http://127.0.0.1:8040（workspace D:\wbshots\r2292）

判据
----
A 互联与追块
 1) 两节点 node_id / 公钥不同（不是同一个库的两个视图）
 2) A 显式加入 B：读 B 的 node/info 登记进 chain_peers，并（带 B 的 token）双向登记
 3) A 出块 #1 后，B 同步能拉到这一块，两节点链头哈希一致
 4) B 出块 #2 后，A 同步能拉到，链头再次一致
 5) 两节点各自 /api/chain/verify 都 ok（对端块的签名用 peer 公钥验过）
B 分叉不重组
 6) 双方同高（#3）但内容不同 -> A 的 peers 报 fork.conflict 含 B
 7) 直接把 B 的 #3 块 import 到 A -> 被拒 fork_conflict，A 本地块不被替换
C 合规口径不变
 8) 资产/代币类交易仍然直接拒（无币）
 9) 合规页「数据境内存储 / 不涉代币」两条仍然 ok，且细节里写出联盟对端数
D 页面（3D 看链）
 10) 节点页签能列出本节点与对端，3D 场景里长出节点标记（gNodes 非空）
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

A = "http://127.0.0.1:8039"
B = "http://127.0.0.1:8040"
OUT, ok_all = [], True


def say(f, n, e=""):
    global ok_all
    if not f:
        ok_all = False
    OUT.append(("PASS" if f else "FAIL") + "  " + n + ("  " + str(e) if e else ""))


def call(base, path, body=None, token=None, method=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=data, headers=headers,
                                 method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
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
    st, j = call(base, "/api/auth/login", {"username": u, "password": p})
    return j.get("token")


def addr_tx(base, token, addr):
    # 门牌号走专用接口（/api/chain/tx 会回 use_dedicated_endpoint，这是有意的：
    # 门牌号要先规范化 + 查重，不能当裸交易塞）
    st, j = call(base, "/api/chain/address/register",
                 {"addr": addr, "display_name": addr.split("@")[0]}, token)
    return st, j


def main():
    ta = login(A, "r229a", "r229-pass-a")
    tb = login(B, "r229b", "r229-pass-b")
    ia = call(A, "/api/chain/node/info")[1]
    ib = call(B, "/api/chain/node/info")[1]
    say(ia["node_id"] != ib["node_id"] and ia["pubkey"] != ib["pubkey"],
        "两个独立节点（node_id / 公钥都不同，各一套 workspace）",
        f"A={ia['node_id']} B={ib['node_id']}")

    # ---------- A 出块 #1 ----------
    st, _ = addr_tx(A, ta, "zhang@wb")
    st2, sealed = call(A, "/api/chain/seal", {}, ta)
    say(st == 200 and st2 == 200, "A 节点登记门牌号并出块 #1",
        f"tx={st} seal={st2} 高度={sealed.get('height')}")

    # ---------- 加入对端 ----------
    st, added = call(A, "/api/chain/peer/add",
                     {"url": B, "peer_token": tb, "self_url": A}, ta)
    st2, peersB = call(B, "/api/chain/peers")
    say(st == 200 and added.get("peer", {}).get("peer_id") == ib["node_id"],
        "A 显式把 B 加进联盟（读对端 node/info 登记，带公钥）",
        f"{st} peer={added.get('peer', {}).get('peer_id')} 公钥={added.get('peer', {}).get('pubkey', '')[:8]}")
    say(any(p["peer_id"] == ia["node_id"] for p in peersB.get("items", [])),
        "双向登记：B 那边也认识 A（不是单向「我认识你」）",
        f"B 的对端 = {[p['peer_id'] for p in peersB.get('items', [])]}")

    # ---------- B 追块 ----------
    st, sync = call(B, "/api/chain/sync", {}, tb)
    ia2 = call(A, "/api/chain/node/info")[1]
    ib2 = call(B, "/api/chain/node/info")[1]
    say(st == 200 and ib2["height"] == ia2["height"] == 1 and ib2["head_hash"] == ia2["head_hash"],
        "B 同步拉到 A 的块：两节点同高、链头哈希一致",
        f"A #{ia2['height']} {ia2['head_hash'][:12]} / B #{ib2['height']} {ib2['head_hash'][:12]}")

    # ---------- B 出块，A 追 ----------
    addr_tx(B, tb, "li@wb")
    call(B, "/api/chain/seal", {}, tb)
    st, sync2 = call(A, "/api/chain/sync", {}, ta)
    ia3 = call(A, "/api/chain/node/info")[1]
    ib3 = call(B, "/api/chain/node/info")[1]
    say(st == 200 and ia3["height"] == ib3["height"] == 2 and ia3["head_hash"] == ib3["head_hash"],
        "B 出块 #2 后 A 同步拉回：反向也通",
        f"A #{ia3['height']} {ia3['head_hash'][:12]} / B #{ib3['height']} {ib3['head_hash'][:12]}")

    va = call(A, "/api/chain/verify")[1]
    vb = call(B, "/api/chain/verify")[1]
    say(va.get("ok") and vb.get("ok") and all(
        c["ok"] for c in va["checks"] if c["name"] == "block_signature"),
        "对端块的签名用 peer 公钥验过，两边整链校验都通过",
        f"A ok={va.get('ok')} / B ok={vb.get('ok')}")

    # ---------- 制造分叉：双方各自在同高再出一块 ----------
    addr_tx(B, tb, "bonly@wb")
    call(B, "/api/chain/seal", {}, tb)                 # B -> #3（内容 B）
    addr_tx(A, ta, "aonly@wb")
    call(A, "/api/chain/seal", {}, ta)                 # A -> #3（内容 A，未同步）
    st, pe = call(A, "/api/chain/peers")
    fork = pe.get("fork") or {}
    say(st == 200 and ib["node_id"] in (fork.get("conflict") or []),
        "同高不同块：A 的节点页报出与 B 的分叉",
        f"高度 #{fork.get('height')} conflict={fork.get('conflict')}")

    exp = call(B, "/api/chain/export?from=3&limit=10")[1]
    mine = call(A, "/api/chain/node/info")[1]
    st, imp = call(A, "/api/chain/import", exp, ta)
    whys = [r.get("why") for r in (imp.get("rejected") or [])]
    ia4 = call(A, "/api/chain/node/info")[1]
    say(st == 200 and "fork_conflict" in whys and ia4["head_hash"] == mine["head_hash"],
        "把 B 的 #3 块直接塞给 A：被拒 fork_conflict，A 不重组、不丢本地块",
        f"rejected={whys}，A 高度 {ia4['height']}（本地头未变）")

    # ---------- 合规口径 ----------
    st, bad = call(A, "/api/chain/tx", {"kind": "token_transfer", "payload": {"to": "x"}}, ta)
    say(st in (400, 422), "资产/代币类交易仍直接拒（联盟互联没带来任何币）",
        f"{st} {bad.get('detail')}")
    comp = call(A, "/api/chain/compliance")[1]
    items = {i["key"]: i for i in comp.get("items", [])}
    say(items.get("domestic", {}).get("ok") and items.get("no_token", {}).get("ok")
        and "联盟对端" in items.get("domestic", {}).get("detail", ""),
        "合规里「数据境内存储 / 不涉代币」仍 ok，且写出了联盟对端数",
        f"score={comp.get('score')}（备案号未回填，属基线）· "
        f"{items.get('domestic', {}).get('detail', '')[:56]}")

    # ---------- 页面 ----------
    from wb_shot import wb_session

    with wb_session(width=1500, height=1000, tag="r229") as s:
        pg = s.page
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"{A}/hud/chain3d.html?token={ta}", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.WBCHAIN && window.WBCHAIN.ready === true", timeout=90000)
        st0 = pg.evaluate("() => window.WBCHAIN.state()")
        pg.evaluate("() => window.WBCHAIN.tab('nodes')")
        pg.wait_for_timeout(1200)
        st1 = pg.evaluate("() => window.WBCHAIN.state()")
        body = pg.evaluate("() => document.getElementById('panel').innerText")
        say(st1["nodeMarkers"] > 0 and len(st1["peers"]) >= 1 and "本节点 ID" in body,
            "节点页列本机与对端，3D 场景里长出节点标记（球 + 连到链头的线）",
            f"标记 {st1['nodeMarkers']} 个 · 对端 {[p['id'] for p in st1['peers']]}")
        s.shot("b-nodes-tab")
        pg.evaluate("() => window.WBCHAIN.tab('chain')")
        pg.wait_for_timeout(800)
        s.shot("a-chain-with-nodes")
        say(not errs, "全程无 JS 报错", str(errs[:2]))

        (ROOT / "docs" / "screenshots").mkdir(parents=True, exist_ok=True)
        (ROOT / "docs" / "screenshots" / "r229-selftest.txt").write_text(
            "\n".join(OUT) + "\n" + ("ALL PASS" if ok_all else "HAS FAIL"), encoding="utf-8")
        print("\n".join(OUT))
        print("ALL PASS" if ok_all else "HAS FAIL")


if __name__ == "__main__":
    main()
