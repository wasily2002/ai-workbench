# -*- coding: utf-8 -*-
"""R243 取证：节点页把「自 #N 起统计」和「RTT / 探它最多等」两处显示出来。

做法说明（重要，报告里也照实写）：
- 探测超时那两行是**真的**：对端 URL 指向一个真在跑的实例，rtt_ms / probe_timeout_ms 由
  探测实测得到；
- 出席历史是**构造的**：直接往这台实例的库里铺 12 块（B 在第 2/5/8 块被排到却没出，第 9 块
  落地「B 复权为验证者」，10~12 块 B 正常出块），目的是把「复权后旧缺席不再算」这个渲染
  结果拍下来。造历史用的是与单测同一套写法，统计口径本身由
  `tests/test_r243_chain_fairness.py` 的 6 条用例守住。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

os.environ.setdefault("WORKBENCH_WORKSPACE", r"D:\wbshots\r243wsc")
os.environ.setdefault("WB_SHOT_DIR", r"D:\wbshots")
os.environ.setdefault("WB_BASE", "http://127.0.0.1:8053")
sys.path.insert(0, r"D:\wasily-work\ai-workbench")

from app import chain_core as cc            # noqa: E402
from app.db import get_conn                 # noqa: E402


def _node_info(base):
    with urllib.request.urlopen(base + "/api/chain/node/info", timeout=10) as r:
        return json.loads(r.read().decode())


def fabricate():
    b_info = _node_info("http://127.0.0.1:8052")
    b_id, b_url = b_info["node_id"], "http://127.0.0.1:8052"
    with get_conn() as c:
        me = cc.ensure_self_node(c)["node_id"]
        cc.peer_register(c, b_id, b_url, b_info.get("pubkey", ""), "B 节点",
                         role="validator")
        for t in ("chain_blocks", "chain_gov_proposals", "chain_gov_votes", "chain_txs"):
            c.execute("DELETE FROM " + t)
        order = sorted([me, b_id])
        for h in range(1, 13):
            exp = order[(h - 1) % 2]
            prop = order[1 - ((h - 1) % 2)] if h in (2, 5, 8) else exp
            c.execute(
                "INSERT INTO chain_blocks(height, hash, prev_hash, merkle, ts, tx_count, "
                "proposer, expected_proposer) VALUES(?,?,?,?,?,?,?,?)",
                (h, cc.h("blk-%d-%s" % (h, prop)), cc.h("prev-%d" % h), cc.h("mk-%d" % h),
                 "2027-01-02T03:%02d:00+00:00" % (h % 60), 0, prop, exp))
        c.execute("INSERT INTO chain_gov_proposals(proposal_id, target, value, proposer, "
                  "quorum_json, created_height, apply_height, applied_height, status) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  ("r243-demo", b_id, "validator", me, json.dumps(order), 6, 9, 9, "applied"))
        c.commit()
    return me, b_id


def main():
    me, b_id = fabricate()
    print("self", me, "peer", b_id)

    from wb_shot import wb_session

    with wb_session(width=1500, height=960, tag="r243") as s:
        s.page.goto(os.environ["WB_BASE"] + "/hud/chain3d.html", wait_until="domcontentloaded")
        s.wait("() => !!window.WBCHAIN && window.WBCHAIN.ready === true", timeout_ms=60000)
        s.shot("a-chain-12")
        s.js("() => window.WBCHAIN.tab('nodes')")
        s.wait("() => (window.WBCHAIN.state().liveness || []).some(i => i.since_reset)")
        txt = s.js("() => document.getElementById('panel').innerText")
        s.shot("b-node-liveness")
        open(r"D:\wbshots\r243_panel.txt", "w", encoding="utf-8").write(txt)
        print(json.dumps({
            "has_since": "起统计" in txt,
            "has_rtt": "来回" in txt,
            "has_timeout": "探它最多等" in txt,
            "liveness": s.js("() => window.WBCHAIN.state().liveness"),
            "peers": s.js("() => window.WBCHAIN.state().peers"),
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
