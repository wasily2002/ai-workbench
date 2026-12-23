"""R82：跨节点凭证链（A→B→C）与离线验签。

为什么必须有多把钥匙的测试：单机上只有一个节点身份，`witness()` 只会签出本节点。
要证明「C 能验到 A」，必须真的用三把独立密钥按链式结构签一遍——否则这条链路
只是同一把钥匙自签自验，测试会假绿。
"""
import json
import os
import sys
import time

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import entity, node_identity  # noqa: E402


# ---------- 造三把独立钥匙，按"节点"行为签名 ----------

def _mk_node(seed: int):
    key = ec.derive_private_key(seed * 7919 + 13, ec.SECP256R1())
    jwk = _jwk_of(key)
    return {"key": key, "jwk": jwk, "did": "did:wb:n:" + str(abs(hash(seed)) % 10**8)}


def _jwk_of(key):
    from cryptography.hazmat.primitives import serialization
    import base64
    pub = key.public_key().public_numbers()
    def b64(i):
        raw = i.to_bytes(32, "big")
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return {"kty": "EC", "crv": "P-256", "x": b64(pub.x), "y": b64(pub.y)}


def _sign(node, world_id, seq, digest):
    msg = node_identity.event_message(world_id, seq, digest)
    der = node["key"].sign(msg, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    import base64
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _receipt(node, state=None, world_id="w_demo", seq=0, ttl=60, extra=None):
    now = int(time.time())
    body = {"did": "did:wb:e:abc", "kind": "object", "capabilities": [],
            "state": state or {"temp": 21}, "link_id": 1, "link_seq": seq, "via": "public",
            "world_id": world_id, "issued_at": now, "expires_at": now + ttl}
    if extra:
        body.update(extra)
    digest = entity._digest(body)
    body["proof"] = {"alg": "EC-P256-SHA256", "signer": node["did"], "message": digest,
                     "signature": _sign(node, world_id, seq, digest), "jwk": node["jwk"]}
    return body


def _hop(parent, node, world_id="w_demo", seq=0, ttl=60, issued_at=None):
    now = int(issued_at if issued_at is not None else time.time())
    digest = entity._digest(parent)
    return {"parent": parent, "by": node["did"], "jwk": node["jwk"],
            "issued_at": now, "expires_at": now + ttl,
            "proof": {"alg": "EC-P256-SHA256", "message": digest,
                      "signature": _sign(node, world_id, seq, digest)}}


@pytest.fixture(scope="module")
def nodes():
    return _mk_node(11), _mk_node(23), _mk_node(37)


# ---------- 用例 ----------

def test_three_nodes_chain_valid(nodes):
    A, B, C = nodes
    rc = _receipt(A)
    h1 = _hop(rc, B)
    h2 = _hop(h1, C)
    r = entity.verify_chain([rc, h1, h2])
    assert r["ok"] is True and r["hops"] == 3
    assert r["distinct_signers"] == 3, r["path"]
    assert r["did"] == "did:wb:e:abc" and r["via"] == "public"


def test_trust_table_gives_identity_binding(nodes):
    A, B, C = nodes
    trust = {A["did"]: A["jwk"], B["did"]: B["jwk"], C["did"]: C["jwk"]}
    rc = _receipt(A)
    r = entity.verify_chain([rc, _hop(rc, B)], trust=trust)
    assert r["ok"] is True, r
    # 固定表里没有这个签名者 → 直接拒（自带的公钥不被采信）
    stranger = _mk_node(97)
    h = _hop(_receipt(stranger), B)
    r2 = entity.verify_chain([h["parent"], h], trust=trust)
    assert r2["ok"] is False and r2["reason"] == "origin:untrusted_signer", r2


def test_nested_outer_hop_expands(nodes):
    A, B, C = nodes
    h2 = _hop(_hop(_receipt(A), B), C)
    r = entity.verify_chain(h2)                       # 只给最外层也要能向内展开
    assert r["ok"] is True and r["hops"] == 3


def test_tamper_middle_state_breaks_chain(nodes):
    A, B, C = nodes
    rc = _receipt(A)
    h1 = _hop(rc, B)
    h1["parent"]["state"] = {"temp": 99}              # 改上游一个字段
    h2 = _hop(h1, C)
    r = entity.verify_chain([rc, h1, h2])
    assert r["ok"] is False
    # 原文被改过：先撞上的是「原文自己的摘要不自洽」
    assert r["reason"] == "origin:digest_mismatch", r


def test_forged_signature_rejected(nodes):
    A, B, C = nodes
    h1 = _hop(_receipt(A), B)
    h2 = _hop(h1, C)
    h2["proof"]["signature"] = h1["proof"]["signature"]   # 拿 B 的签名冒充 C
    r = entity.verify_chain([h1["parent"], h1, h2])
    assert r["ok"] is False and r["reason"].endswith("bad_signature"), r


def test_wrong_jwk_rejected(nodes):
    A, B, C = nodes
    h1 = _hop(_receipt(A), B)
    h2 = _hop(h1, C)
    h2["jwk"] = A["jwk"]                              # 声称是 A 签的中继
    r = entity.verify_chain([h1["parent"], h1, h2])
    assert r["ok"] is False and r["reason"].endswith("bad_signature"), r


def test_expired_hop_rejected(nodes):
    A, B, C = nodes
    rc = _receipt(A)
    h1 = _hop(rc, B, ttl=-5)                          # 已经过期的一跳
    r = entity.verify_chain([rc, h1])
    assert r["ok"] is False and r["reason"] == "hop1:expired", r


def test_digest_discontinuous_rejected(nodes):
    A, B, C = nodes
    rc = _receipt(A)
    other = _receipt(A, state={"temp": 30})           # 另一份合法凭证
    h1 = _hop(other, B)                               # 签的是另一份
    r = entity.verify_chain([rc, h1])
    assert r["ok"] is False and r["reason"] == "hop1:digest_discontinuous", r


def test_time_travel_rejected(nodes):
    A, B, C = nodes
    rc = _receipt(A)
    h1 = _hop(rc, B, issued_at=time.time())
    h2 = _hop(h1, C, issued_at=time.time() - 30)       # 下一跳比上一跳更早
    r = entity.verify_chain([rc, h1, h2])
    assert r["ok"] is False and r["reason"] == "hop2:time_travel", r


def test_too_long_rejected(nodes):
    A, B, C = nodes
    chain = [_receipt(A)]
    for i in range(5):
        chain.append(_hop(chain[-1], A))
    r = entity.verify_chain(chain)
    assert r["ok"] is False and r["reason"] == "too_long"


def test_empty_chain_rejected():
    assert entity.verify_chain([])["reason"] == "empty_chain"
    assert entity.verify_chain({"x": 1})["reason"] == "origin:no_proof"


def test_local_witness_does_not_extend_ttl():
    """本节点做中继：只能压短，不能续命。"""
    from app import entity as _e
    now = int(time.time())
    core = {"did": "did:wb:e:local1", "kind": "object", "capabilities": [], "state": {"t": 1},
            "link_id": 1, "link_seq": 0, "via": "public", "world_id": "w_demo",
            "issued_at": now, "expires_at": now + 10}
    rc = {**core, "proof": _e._sign_body(core)}
    assert rc["proof"] and rc["proof"].get("jwk")
    hop = entity.witness(rc, ttl=600)
    assert hop["expires_at"] - int(time.time()) <= 10
    assert hop["parent"]["did"] == rc["did"]
    r = entity.verify_chain([rc, hop])
    assert r["ok"] is True, r
    # 单机上只可能有一个签名者——这一点要如实报出来，不能假装多节点
    assert r["distinct_signers"] == 1


def test_local_witness_needs_receipt():
    with pytest.raises(entity.EntityError):
        entity.witness({"did": "x"})


def test_local_two_hop_chain_valid():
    """本节点连做两跳中继（A→B→C 在同机复现）。

    这里踩过一个坑：第二跳如果按「输入凭证自己的 world_id」去签，验的时候用的是
    链头凭证的 world_id，签名域不一致 → hop2:bad_signature。所以 witness 必须
    沿 parent 找回链头再签。
    """
    from app import entity as _e
    now = int(time.time())
    core = {"did": "did:wb:e:local2", "kind": "object", "capabilities": [], "state": {"t": 2},
            "link_id": 1, "link_seq": 7, "via": "public", "world_id": "w_demo",
            "issued_at": now, "expires_at": now + 60}
    rc = {**core, "proof": _e._sign_body(core)}
    hop1 = _e.witness(rc, ttl=60)
    hop2 = _e.witness(hop1, ttl=60)
    r = _e.verify_chain([rc, hop1, hop2])
    assert r["ok"] is True and r["hops"] == 3 and r["reason"] == "valid", r
    assert r["distinct_signers"] == 1
    assert _e.verify_chain(hop2)["ok"] is True      # 只给最外层也能展开
