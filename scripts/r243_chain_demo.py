"""R243 取证：两节点互联 → 降为观察者 → 复权 → 看活跃度是不是「自 #N 起统计」。

跑法（两个干净实例已在 8051 / 8052 起来）：
  $env:PYTHONPATH='D:\wasily-work\ai-workbench'; .\.venv\Scripts\python.exe scripts\r243_chain_demo.py
输出 JSON：提案/投票/落地高度、liveness、peers 的 rtt 与超时。

顺序很关键：治理提案是**先上链、再投票** —— 提案要落进块里才长成 chain_gov_proposals 的一行，
所以提完必须先 pump 出块，等它对端也同步到，才投得上票。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

A = "http://127.0.0.1:8051"
B = "http://127.0.0.1:8052"


def call(base, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return json.loads(raw)
        except Exception:
            return {"error": raw[:200], "status": e.code}


def sync_both():
    for base in (A, B):
        try:
            call(base, "/api/chain/sync", {"push": True})
        except Exception:
            pass


def seal_once():
    for base in (A, B):
        r = call(base, "/api/chain/seal", {"max_txs": 20})
        if r.get("ok") or r.get("height"):
            sync_both()
            return r
    return {}


def pump(rounds=10):
    for _ in range(rounds):
        seal_once()
    sync_both()


def gov_of(base, pid):
    try:
        for g in call(base, "/api/chain/gov").get("items") or []:
            if g.get("proposal_id") == pid:
                return g
    except Exception:
        pass
    return None


def wait_proposal(pid, base=A, rounds=12):
    for _ in range(rounds):
        g = gov_of(base, pid)
        if g:
            return g
        seal_once()
    return None


def main():
    out = {"nodes": {}}
    ia = call(A, "/api/chain/node/info")
    ib = call(B, "/api/chain/node/info")
    out["nodes"] = {"A": ia.get("node_id"), "B": ib.get("node_id")}

    call(A, "/api/chain/peer/add", {"url": B})
    call(B, "/api/chain/peer/add", {"url": A})
    sync_both()

    # 先铺 4 块：让两台的链、RTT 采样都到位
    for _ in range(4):
        seal_once()
    out["height_before"] = call(A, "/api/chain/stats").get("height")

    # ① 降 B 为观察者：提案上链 → 两台都投赞成 → 等落地
    dem = call(A, "/api/chain/gov/propose", {"target": ib["node_id"], "value": "observer"})
    pid = dem.get("proposal_id")
    out["demote"] = {"proposal_id": pid, "quorum": dem.get("quorum")}
    out["demote_row_seen_at"] = (wait_proposal(pid) or {}).get("status")
    out["vote_a"] = call(A, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"})
    out["b_sees_proposal"] = bool(wait_proposal(pid, B, rounds=6))
    out["vote_b"] = call(B, "/api/chain/gov/vote", {"proposal_id": pid, "vote": "yes"})
    pump(6)
    out["demote_row_final"] = gov_of(A, pid)
    out["liveness_after_demote"] = call(A, "/api/chain/liveness")

    # ② 复权：此刻只有 A 是验证者，quorum 只有 A 一票，投完即过半
    pro = call(A, "/api/chain/gov/promote", {"node_id": ib["node_id"]})
    pid2 = pro.get("proposal_id")
    out["promote"] = {"proposal_id": pid2, "quorum": pro.get("quorum"),
                      "error": pro.get("error")}
    if pid2:
        out["promote_row_seen_at"] = (wait_proposal(pid2) or {}).get("status")
        out["vote_a2"] = call(A, "/api/chain/gov/vote", {"proposal_id": pid2, "vote": "yes"})
        pump(8)
        out["promote_row_final"] = gov_of(A, pid2)

    # ③ 复权后再铺几块，看统计起点
    pump(6)
    live = call(A, "/api/chain/liveness")
    out["liveness_after_promote"] = live
    peers = call(A, "/api/chain/peers")
    out["peers_final"] = {"items": [{k: p.get(k) for k in
                                     ("peer_id", "url", "rtt_ms", "probe_timeout_ms", "role")}
                                    for p in (peers.get("items") or [])]}
    out["head"] = call(A, "/api/chain/stats").get("height")

    items = {i["node_id"]: i for i in live.get("items", [])}
    b = items.get(ib["node_id"], {})
    out["verdict"] = {
        "b_since_reset": b.get("since_reset"),
        "b_from_height": b.get("from_height"),
        "b_role_since": b.get("role_since"),
        "b_missed": b.get("missed"),
        "b_in_suggest": ib["node_id"] in (live.get("suggest") or []),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
