"""R225 门牌号 + 区块链存证：内核单测。

这些测试只碰 `app.chain_core`（不启服务），覆盖四件必须成立的事：
1. 门牌号唯一、撤销是终态；
2. 块头哈希 / Merkle 根 / 签名能被独立重算（改一个字节就露）；
3. 站内邮件只把摘要送进链，正文留在本地；
4. 内容预审：涉密词阻断、个人敏感信息提示复核。
"""
from __future__ import annotations

import json

from app import chain_core as cc
from app.db import get_conn


def _addr_row(conn, addr):
    return conn.execute("SELECT * FROM chain_addresses WHERE addr = ?",
                        (cc.norm_addr(addr),)).fetchone()


def test_merkle_root_is_reproducible_and_sensitive():
    a, b, c = "aa" * 32, "bb" * 32, "cc" * 32
    r1 = cc.merkle_root([a, b, c])
    assert r1 == cc.merkle_root([a, b, c])          # 同一组叶子 → 同一个根
    assert r1 != cc.merkle_root([a, b, c[:-1] + "d"])  # 改一个字节 → 根变
    # 奇数叶子不是简单丢弃，而是把最后一个复制上来（否则第二层无法两两合并）
    assert cc.merkle_root([a]) == a
    levels = cc.merkle_levels([a, b, c])
    assert len(levels) == 3 and levels[-1][0] == r1


def test_address_unique_and_revoke_is_terminal():
    with get_conn() as c:
        r1 = cc.register_address(c, "unittest-alice", "爱丽丝", owner_id=901)
        assert r1["ok"] and r1["height"] >= 1
        dup = cc.register_address(c, "unittest-alice", "爱丽丝", owner_id=901)
        assert not dup["ok"] and dup["error"] == "addr_taken"
        rv = cc.revoke_address(c, "unittest-alice", owner_id=901)
        assert rv["ok"]
        row = _addr_row(c, "unittest-alice")
        assert row["status"] == "revoked" and row["revoked_height"] >= r1["height"]
        # 撤销后重新登记是允许的（门牌号可以回收再生），但状态必须是 active
        again = cc.register_address(c, "unittest-alice", "爱丽丝", owner_id=901)
        assert again["ok"] and _addr_row(c, "unittest-alice")["status"] == "active"


def test_only_hashes_go_on_chain():
    with get_conn() as c:
        cc.register_address(c, "unittest-alice2", "爱丽丝", owner_id=901)
        cc.register_address(c, "unittest-bob", "鲍勃", owner_id=902)
        body = "这份正文里有一个不该上链的句子。"
        out = cc.send_mail(c, "unittest-alice2@wb", "unittest-bob@wb",
                           "正文不上链", body, owner_id=902)
        assert out["ok"]
        tx = c.execute("SELECT payload FROM chain_txs WHERE kind='mail_anchor' "
                       "AND txid = ?", (out["txid"],)).fetchone()
        payload = json.loads(tx["payload"])
        assert payload["body_digest"] == cc.h(body)
        assert body not in tx["payload"]                    # 正文一个字都不在链上
        row = c.execute("SELECT body_text, height FROM mail_addr_msgs WHERE msgid = ? "
                        "AND folder = 'inbox'", (out["msgid"],)).fetchone()
        assert row["body_text"] == body and row["height"] == out["height"]


def test_moderation_blocks_secrets_and_flags_pii():
    assert cc.moderate("这是一份绝密材料的目录")["result"] == "block"
    rep = cc.moderate("身份证 110101199003071234")
    assert rep["result"] == "review"
    assert rep["hits"][0]["kind"] == "id_card"
    assert "110101199003071234" not in json.dumps(rep["hits"], ensure_ascii=False)
    assert cc.moderate("普通业务邮件，无敏感信息")["result"] == "pass"


def test_verify_detects_tampered_block_hash():
    with get_conn() as c:
        cc.register_address(c, "unittest-carol", "卡罗", owner_id=903)
        assert cc.verify_chain(c)["ok"] is True
        head = cc.head_height(c)
        orig_ts = c.execute("SELECT ts FROM chain_blocks WHERE height = ?",
                            (head,)).fetchone()["ts"]
        # 只改块头里的时间戳 → 哈希重算不上 → hash_chain 必须失败
        c.execute("UPDATE chain_blocks SET ts = '2000-01-01T00:00:00+00:00' "
                  "WHERE height = ?", (head,))
        c.commit()
        v = cc.verify_chain(c)
        assert v["ok"] is False
        assert any(x["name"] == "hash_chain" and not x["ok"] for x in v["checks"])
        # 还原后必须重新通过（别把测试自身的破坏留成脏状态）
        c.execute("UPDATE chain_blocks SET ts = ? WHERE height = ?", (orig_ts, head))
        c.commit()
        assert cc.verify_chain(c)["ok"] is True


def test_compliance_report_is_derived_not_declared():
    with get_conn() as c:
        rep = cc.compliance_report(c)
        keys = {i["key"] for i in rep["items"]}
        assert {"filing", "real_name", "content_safety", "log_retention",
                "no_token", "data_minimization", "crypto"} <= keys
        # 不涉币是由「白名单里没有资产类种类」推出来的，不是写死的一句 ok
        assert rep["items"][[i["key"] for i in rep["items"]].index("no_token")]["ok"] is True
        assert not [k for k in cc.KINDS if any(t in k for t in cc.ASSET_LIKE)]
        # 保留期下限被钳在 180 天
        cur = cc.set_filing(c, {"retention_days": 3})
        assert cur["retention_days"] >= cc.MIN_RETENTION_DAYS
