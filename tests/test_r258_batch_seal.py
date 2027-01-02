# -*- coding: utf-8 -*-
"""R258：门牌号邮件「攒几笔再出块」。

R257 那轮发三封自测信，结果是**每封各自成一块**（高度 3→6），`pending` 归 0，
再点出块就回 `nothing_to_seal` —— 因为 `send_mail()` 内部无条件 `seal()`，
API 层也不看 body 里的 `seal`。一笔一块时块根 = 那笔摘要本身，Merkle 树退化成一条线，
3D 里点开方块没有树可看。
"""
from app import chain_core as cc
from app.db import get_conn


def _mk_addr(conn, addr="tester@wb"):
    res = cc.register_address(conn, addr, display_name="测试", note="R258")
    assert res.get("ok") is not False, res
    return res


def test_seal_false_queues_instead_of_sealing():
    with get_conn() as conn:
        _mk_addr(conn)
        height0 = cc.head_height(conn)
        r = cc.send_mail(conn, "tester@wb", "tester@wb", "批 1", "正文一", seal_it=False)
        assert r["ok"], r
        assert r.get("skip_seal") is True
        assert cc.head_height(conn) == height0, "seal_it=False 不允许长块"
        assert cc.pending_count(conn) >= 1


def test_batch_lands_in_one_block_with_materialized_merkle():
    with get_conn() as conn:
        _mk_addr(conn, "batch@wb")
        for i in range(3):
            r = cc.send_mail(conn, "batch@wb", "batch@wb", f"批信 {i}", f"正文 {i}", seal_it=False)
            assert r["ok"], r
        assert cc.pending_count(conn) == 3
        sealed = cc.seal(conn)
        assert sealed["ok"], sealed
        assert sealed["tx_count"] == 3, "三笔必须同块"

        blk = conn.execute("SELECT * FROM chain_blocks WHERE height = ?",
                           (sealed["height"],)).fetchone()
        digests = [r[0] for r in conn.execute(
            "SELECT digest FROM chain_txs WHERE height = ? ORDER BY idx",
            (sealed["height"],)).fetchall()]
        levels = cc.merkle_levels(digests)
        assert len(levels) == 3, f"3 片叶子应有 3 层（叶/归并/根），实际 {len(levels)}"
        assert len(levels[0]) == 3
        assert levels[-1][0] == blk["merkle"]
        # 层级不能是退化的一根线：中间必须有归并层，且两片
        assert len(levels[1]) == 2

        v = cc.verify_chain(conn)
        assert v["ok"], v


def test_three_separate_sends_still_make_three_blocks():
    """默认行为不变：不传 seal_it 时发一封即出一块（老页面/老脚本不被打断）。"""
    with get_conn() as conn:
        _mk_addr(conn, "single@wb")
        h0 = cc.head_height(conn)
        r = cc.send_mail(conn, "single@wb", "single@wb", "单发", "正文")
        assert r["ok"], r
        assert cc.head_height(conn) == h0 + 1
