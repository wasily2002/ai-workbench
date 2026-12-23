"""R83：撤回级联 + 信任表。

R82 解决了「凭证能不能验」，R83 要回答「验通了还该不该认」：
一条链被撤回后，它派生出的所有凭证——包括被中继过多次的那些——都必须立刻失效。
级联不需要遍历：链上每一跳都共享同一个 `link_id`。
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.entity import EntityError
from app.main import app

client = TestClient(app)
A = {"X-User-Id": "1"}
B = {"X-User-Id": "2"}


def _reg(name):
    r = client.post("/api/entity", headers=A, json={
        "name": name, "kind": "object", "world_id": "w_r83",
        "capabilities": ["ping"], "visibility": "link",
        "state": {"pose": {"x": 0, "y": 0, "z": -10}, "size": {"w": 1, "h": 2, "d": 1}},
    })
    assert r.status_code == 200, r.text
    return r.json()


def _did_of(name):
    for e in client.get("/api/entity?world_id=w_r83", headers=A).json()["entities"]:
        if e["name"] == name:
            return e["did"]
    raise AssertionError(name)


def _setup(name):
    ent = _reg(name)
    did = _did_of(name)
    observer = client.get("/api/entity/whoami", headers=B).json()["actor"]
    link = client.post(f"/api/entity/{did}/link", headers=A,
                       json={"to_did": observer, "world_id": "w_r83"}).json()
    rc = client.post(f"/api/entity/{did}/observe", headers=B,
                     json={"camera": {"pos": {"x": 0, "y": 1, "z": 0}, "yaw": 0, "fov_h": 60},
                           "occluders": [],           # 同世界多个测试实体会互相遮挡，这里显式清空
                           "ttl": 120}).json()
    assert rc.get("proof"), rc
    return did, link, rc


def test_revoked_link_kills_live_receipt():
    did, link, rc = _setup("r83-撤回")
    assert client.post("/api/entity/verify-live", json={"receipt": rc}).json()["ok"] is True

    r = client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    assert r.status_code == 200, r.text

    # 凭证本身的签名与时效都还在有效期内，但链已撤 → 必须判死
    assert client.post("/api/entity/verify-receipt", json={"receipt": rc}).json()["ok"] is True
    live = client.post("/api/entity/verify-live", json={"receipt": rc}).json()
    assert live["ok"] is False and live["reason"] == "revoked", live
    assert live["link"]["status"] == "revoked"


def test_cascade_covers_relayed_chain():
    """级联的关键：中继过的凭证也一起死，不需要逐跳遍历。"""
    did, link, rc = _setup("r83-级联")
    hop = client.post("/api/entity/witness", headers=A, json={"receipt": rc}).json()
    assert client.post("/api/entity/verify-chain", json={"chain": [rc, hop]}).json()["ok"] is True

    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)

    revoked = [link["link_id"]]
    r = client.post("/api/entity/verify-chain",
                    json={"chain": [rc, hop], "revoked": revoked}).json()
    # verify-chain 走 origin 的 verify_receipt，撤回后 origin 先死 → 整条链死
    assert r["ok"] is False and r["reason"] == "origin:revoked", r


def test_revocations_endpoint_is_public_and_auditable():
    did, link, rc = _setup("r83-清单")
    client.post(f"/api/entity/links/{link['link_id']}/revoke", headers=A)
    r = client.get(f"/api/entity/{did}/revocations")        # 不带任何身份
    assert r.status_code == 200
    rows = r.json()["revocations"]
    assert any(x["link_id"] == link["link_id"] for x in rows), rows
    row = [x for x in rows if x["link_id"] == link["link_id"]][0]
    assert row["revoked_at"]
    # 带账本事件，第三方可与账本对照（同库时事件一定在）
    assert row["ledger_seq"]


def test_is_live_shapes():
    from app import entity
    with get_conn() as conn:
        assert entity.is_live(conn, 0)["status"] == "no_link"
        assert entity.is_live(conn, 999999)["status"] == "unknown_link"
        assert entity.is_live(conn, "x")["status"] == "bad_link_id"


def test_trust_store_roundtrip():
    from app import entity, node_identity
    jwk = node_identity.public_jwk()
    did = "did:wb:n:r83-demo"
    r = client.post("/api/entity/trust", headers=A,
                    json={"did": did, "jwk": jwk, "label": "本机自测节点"})
    assert r.status_code == 200 and r.json()["action"] in ("added", "updated"), r.text
    rows = client.get("/api/entity/trust", headers=A).json()["trust"]
    assert any(x["did"] == did and x["label"] == "本机自测节点" for x in rows)
    with get_conn() as conn:
        m = entity.trust_map(conn)
    assert m[did]["kty"] == "EC"
    # 清掉，避免污染其它用例
    client.delete(f"/api/entity/trust/{did}", headers=A)


def test_trust_rejects_garbage():
    r = client.post("/api/entity/trust", headers=A,
                    json={"did": "", "jwk": {"kty": "EC", "crv": "P-256"}})
    assert r.status_code == 400
    r2 = client.post("/api/entity/trust", headers=A,
                     json={"did": "did:wb:n:x", "jwk": {"kty": "RSA"}})
    assert r2.status_code == 400


def test_strict_chain_uses_stored_trust():
    """strict=true：用本机信任表当锚，凭证自带的公钥不被采信。

    用两把**外部**钥匙签（本机节点永远信自己，不能拿本机签的来测这条）。
    """
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_r82_chain import _hop, _mk_node, _receipt

    x, y = _mk_node(301), _mk_node(302)
    rc = _receipt(x)
    hop = _hop(rc, y)
    r = client.post("/api/entity/verify-chain", json={"chain": [rc, hop], "strict": True}).json()
    assert r["ok"] is False and r["reason"] == "origin:untrusted_signer", r

    client.post("/api/entity/trust", headers=A,
                json={"did": x["did"], "jwk": x["jwk"], "label": "外部节点 x"})
    try:
        r2 = client.post("/api/entity/verify-chain",
                         json={"chain": [rc, hop], "strict": True}).json()
        # 只登记了原文签名者，中继签名者还不在表里
        assert r2["ok"] is False and r2["reason"] == "hop1:untrusted_signer", r2

        client.post("/api/entity/trust", headers=A,
                    json={"did": y["did"], "jwk": y["jwk"], "label": "外部节点 y"})
        try:
            r3 = client.post("/api/entity/verify-chain",
                             json={"chain": [rc, hop], "strict": True}).json()
            assert r3["ok"] is True and r3["distinct_signers"] == 2, r3
        finally:
            client.delete(f"/api/entity/trust/{y['did']}", headers=A)
    finally:
        client.delete(f"/api/entity/trust/{x['did']}", headers=A)


def test_public_receipt_has_no_link_and_stays_live():
    """public 观察不依赖链：没有 link_id 的凭证不能被"查不到链"误判成已撤回。"""
    r = client.post("/api/entity", headers=A, json={
        "name": "r83-public", "kind": "object", "world_id": "w_r83",
        "visibility": "public", "state": {"pose": {"x": 0, "y": 0, "z": -10},
                                          "size": {"w": 1, "h": 1, "d": 1}}})
    did = r.json()["did"]
    rc = client.post(f"/api/entity/{did}/observe", headers=B,
                     json={"camera": {"pos": {"x": 0, "y": 1, "z": 0}, "yaw": 0, "fov_h": 60},
                           "occluders": [], "ttl": 120}).json()
    assert rc["proof"] and rc.get("link_id") is None
    live = client.post("/api/entity/verify-live", json={"receipt": rc}).json()
    assert live["ok"] is True and live["link"]["status"] == "no_link_public", live


def test_foreign_link_id_not_mistaken_for_local_revocation():
    """link_id 只在本节点库里唯一；别的节点同号链不等于本机那条。"""
    from app import entity
    with get_conn() as conn:
        st = entity.is_live(conn, 1, expect_did="did:wb:e:other-node-entity")
    assert st["status"] in ("foreign_link_id", "unknown_link"), st
