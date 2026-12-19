"""P6-4 节点签名：/node/* 用 DID 私钥签请求，token 退化为兼容通道。"""
import json
import time

from cryptography.hazmat.primitives.asymmetric import ec

from app.config import settings
from app.db import get_conn
from app.did_auth import b64u_encode, did_from_jwk, ensure_user
from app.node_auth import sign_request


def _identity():
    key = ec.generate_private_key(ec.SECP256R1())
    nums = key.public_key().public_numbers()
    jwk = {
        "crv": "P-256",
        "kty": "EC",
        "x": b64u_encode(nums.x.to_bytes(32, "big")),
        "y": b64u_encode(nums.y.to_bytes(32, "big")),
    }
    did = did_from_jwk(jwk)
    with get_conn() as conn:
        ensure_user(conn, did, jwk)
        conn.commit()
    return key, jwk, did


def test_did_signed_request_ok(client):
    key, _jwk, did = _identity()
    h = sign_request(key, did, "GET", "/node/info")
    r = client.get("/node/info", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["auth_mode"] == "did"


def test_replay_rejected(client):
    key, _jwk, did = _identity()
    h = sign_request(key, did, "GET", "/node/info")
    assert client.get("/node/info", headers=h).status_code == 200
    again = client.get("/node/info", headers=h)
    assert again.status_code == 401
    assert again.json()["detail"] == "replayed_nonce"


def test_clock_skew_rejected(client):
    key, _jwk, did = _identity()
    h = sign_request(key, did, "GET", "/node/info", ts=int(time.time()) - 1000)
    r = client.get("/node/info", headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "clock_skew"


def test_unknown_did_rejected(client):
    key = ec.generate_private_key(ec.SECP256R1())
    nums = key.public_key().public_numbers()
    jwk = {"crv": "P-256", "kty": "EC",
           "x": b64u_encode(nums.x.to_bytes(32, "big")),
           "y": b64u_encode(nums.y.to_bytes(32, "big"))}
    did = did_from_jwk(jwk)                 # 没有 ensure_user：未登记
    h = sign_request(key, did, "GET", "/node/info")
    r = client.get("/node/info", headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "unknown_did"


def test_tampered_target_rejected(client):
    key, _jwk, did = _identity()
    h = sign_request(key, did, "GET", "/node/peers")   # 签的是 /node/peers
    r = client.get("/node/info", headers=h)             # 实际请求 /node/info
    assert r.status_code == 401 and r.json()["detail"] == "bad_signature"


def test_token_still_works_when_enforced(client, monkeypatch):
    monkeypatch.setattr(settings, "WORKBENCH_API_TOKEN", "s3cr3t")
    assert client.get("/node/info").status_code == 401
    assert client.get("/node/info", headers={"X-LAN-Token": "s3cr3t"}).status_code == 200
    # DID 签名同样放行（不需要共享 token）
    key, _jwk, did = _identity()
    h = sign_request(key, did, "GET", "/node/info")
    r = client.get("/node/info", headers=h)
    assert r.status_code == 200 and r.json()["auth_mode"] == "did"
