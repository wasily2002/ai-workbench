"""R243：出块活跃度按角色变更截窗 + 探测超时按 RTT 自适应。

两件事都是「链上判人不公平」这一类问题：
1. 复权（观察者→验证者）后不清零缺席计数 → 刚回来就提示降级，等于让人再被降一次；
2. 1.2 s 的固定探测超时只在本机 loopback 验过 → 跨公网高 RTT 对端被误判缺席 → 接管出块 → 分叉。

这里只碰 `app.chain_core.liveness` / `_absent_by_chain` 与 `app.chain_api` 的探测口径，不启服务。
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import chain_api as ca
from app import chain_core as cc
from app.db import get_conn


def _fresh_chain(c):
    """把链清回空，好让每个用例自己铺「只给活跃度看」的块。

    同一模块共用一份库（conftest 按模块族还原基线），前一个用例的块会撞 next 的 height，
    而且 peer_register 自己也会落块，所以登记完对端还要再清一次。
    """
    for t in ("chain_blocks", "chain_gov_proposals", "chain_gov_votes", "chain_txs"):
        c.execute("DELETE FROM " + t)
    c.commit()


def _fake_block(c, h, proposer, expected):
    """直接铺一块「只给活跃度看」的块：不走 seal，因为这里测的是统计口径而不是共识。"""
    c.execute(
        "INSERT INTO chain_blocks(height, hash, prev_hash, merkle, ts, tx_count, proposer, "
        "expected_proposer) VALUES(?,?,?,?,?,?,?,?)",
        (h, cc.h("blk-%d-%s" % (h, proposer)), cc.h("prev-%d" % h), cc.h("merkle-%d" % h),
         "2027-01-01T00:00:00+00:00", 0, proposer, expected))


def _reset_probe_state():
    ca._PROBE_RTT.clear()
    ca._PROBE_BACKOFF.clear()
    ca._PROBE_CACHE.clear()


def test_missed_evidence_is_cut_at_role_change_height():
    """B 缺席 3 次 → 被降级 → 复权 → 之后正常出块：旧缺席不能算在它头上。"""
    with get_conn() as c:
        me = cc.ensure_self_node(c)["node_id"]
        b = "b" * 64
        cc.peer_register(c, b, "http://127.0.0.1:9", "pk-b", "B 节点", role="validator")
        _fresh_chain(c)
        # 1..9：B 在第 2/5/8 块被排到却没出（3 次缺席），其余由本机出
        for h in range(1, 10):
            exp = b if h in (2, 5, 8) else me
            _fake_block(c, h, me, exp)
        # 第 9 块落地「B 复权为验证者」
        c.execute("INSERT INTO chain_gov_proposals(proposal_id, target, value, proposer, "
                  "quorum_json, created_height, apply_height, applied_height, status) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  ("p-r243", b, "validator", me, json.dumps(sorted([me, b])), 6, 9, 9, "applied"))
        # 10..12：B 按轮次出块，全部出了
        for h in range(10, 13):
            _fake_block(c, h, b, b)
        c.commit()

        live = cc.liveness(c)
        item = next(i for i in live["items"] if i["node_id"] == b)
        assert item["missed"] == 0, "复权前的 3 次缺席不该再算到它头上"
        assert item["since_reset"] is True
        assert item["role_since"] == 9
        assert item["from_height"] == 10
        assert b not in live["suggest"]
        # 本机的统计不受影响：窗口下界照旧
        mine = next(i for i in live["items"] if i["node_id"] == me)
        assert mine["since_reset"] is False and mine["from_height"] == live["from_height"]


def test_without_role_change_old_rule_still_fires():
    """没改过角色 → 口径与 R243 前一致：缺席满 3 次就要建议降级（别把规则改没了）。"""
    with get_conn() as c:
        me = cc.ensure_self_node(c)["node_id"]
        b = "c" * 64
        cc.peer_register(c, b, "http://127.0.0.1:9", "pk-c", "C 节点", role="validator")
        _fresh_chain(c)
        for h in range(1, 7):
            _fake_block(c, h, me, b if h in (2, 4, 6) else me)
        c.commit()
        live = cc.liveness(c)
        item = next(i for i in live["items"] if i["node_id"] == b)
        assert item["missed"] == 3 and item["since_reset"] is False
        assert b in live["suggest"]


def test_absent_by_chain_skips_pre_promotion_debt():
    """刚复权的节点不该因为复权前的旧账被从接替序列里跳过。"""
    with get_conn() as c:
        me = cc.ensure_self_node(c)["node_id"]
        ids = ["a" * 64, "b" * 64, "c" * 64]
        for i, nid in enumerate(ids):
            cc.peer_register(c, nid, "http://127.0.0.1:%d" % (9100 + i), "pk" + str(i),
                             "N%d" % i, role="validator")
        _fresh_chain(c)
        # 窗口里：b 被排到 4 次全缺席（够「一直缺席」的判据）
        for h in range(1, 9):
            exp = ids[h % 3]
            if exp == ids[1]:
                _fake_block(c, h, me if exp != me else ids[2], exp)
            else:
                _fake_block(c, h, exp, exp)
        c.commit()
        assert ids[1] in cc._absent_by_chain(c)
        # 第 8 块落地 b 复权 → 旧账作废，先不算它缺席
        c.execute("INSERT INTO chain_gov_proposals(proposal_id, target, value, proposer, "
                  "quorum_json, created_height, apply_height, applied_height, status) "
                  "VALUES(?,?,?,?,?,?,?,?,?)",
                  ("p-r243-b", ids[1], "validator", me, json.dumps(sorted(ids)), 5, 8, 8, "applied"))
        c.commit()
        assert ids[1] not in cc._absent_by_chain(c)


# ------------------------------------------------------------------ 自适应探测超时
class _SlowHandler(BaseHTTPRequestHandler):
    delay = 1.5

    def do_GET(self):  # noqa: N802
        time.sleep(self.delay)
        body = json.dumps({"height": 7, "head_hash": "x", "role": "validator"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # 静音
        return


def _serve_slow(delay: float):
    h = type("H", (_SlowHandler,), {"delay": delay})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_port


def test_probe_timeout_scales_with_measured_rtt():
    _reset_probe_state()
    url = "http://198.51.100.7:8080"          # 保留测试网段，只用来算数，不发请求
    assert ca._probe_timeout(url) == ca.PROBE_TIMEOUT      # 没有样本 → 局域网口径
    ca._note_probe_ok(url, 0.90)
    assert ca._probe_timeout(url) >= 2.5 * 0.9 + 0.6 - 1e-6
    ca._note_probe_ok(url, 3.0)                            # 慢慢收敛到高延迟
    assert ca._probe_timeout(url) <= ca.PROBE_TIMEOUT_MAX
    assert ca._probe_timeout(url) > 2.5 * 1.8


def test_slow_peer_is_not_declared_absent_on_first_failure():
    """1.5 s 才回包的对端：自适应超时下必须能探到，不能被当成「没吭声」。"""
    _reset_probe_state()
    srv, url = _serve_slow(1.5)
    try:
        j = ca._http_json_soft(url + "/api/chain/node/info", confirm=True)
        assert j.get("height") == 7, "二次确认后应当探到这台慢对端"
        # 采样之后这一路的超时应随之放大，避免下次又白等一轮
        assert ca._probe_timeout(url) >= 2.5 * 1.0 + 0.6
        assert ca._PROBE_BACKOFF.get(ca._probe_host(url)) is None
    finally:
        srv.shutdown()


def test_hung_peer_cost_stays_bounded():
    """连上就不答的对端：没 RTT 样本时升档上限 2.5 s，不许把 R239 的「别被 hung 拖死」打回去。"""
    _reset_probe_state()
    srv, url = _serve_slow(30.0)
    try:
        t0 = time.monotonic()
        j = ca._http_json_soft(url + "/api/chain/node/info", confirm=True)
        cost = time.monotonic() - t0
        assert j == {}
        assert cost < 8.0, "hung 对端一次最多吃掉确认路径的两个上限，不能无限等"
        assert ca._probe_timeout(url) <= ca.PROBE_TIMEOUT_ESCALATE_CAP
    finally:
        srv.shutdown()
