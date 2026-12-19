"""P6-1 / P6-2：DID 挑战-签名登录 + 空间按 DID 派生。

客户端用 P-256 生成密钥，签 `wb-did-login:<did>:<nonce>`（raw r||s，与 WebCrypto 一致）。
"""
import base64
import json

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from app import did_auth


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _keypair():
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    jwk = {
        "crv": "P-256",
        "kty": "EC",
        "x": _b64u(nums.x.to_bytes(32, "big")),
        "y": _b64u(nums.y.to_bytes(32, "big")),
    }
    return priv, jwk


def _sign(priv, did: str, nonce: str) -> str:
    der = priv.sign(did_auth.sign_payload(did, nonce), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return _b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def _login(client, priv=None, jwk=None, did=None, display_name="tester"):
    priv = priv or ec.generate_private_key(ec.SECP256R1())
    if jwk is None:
        nums = priv.public_key().public_numbers()
        jwk = {
            "crv": "P-256", "kty": "EC",
            "x": _b64u(nums.x.to_bytes(32, "big")),
            "y": _b64u(nums.y.to_bytes(32, "big")),
        }
    did = did or did_auth.did_from_jwk(jwk)
    ch = client.get("/api/auth/did/challenge", params={"jwk": json.dumps(jwk)})
    assert ch.status_code == 200, ch.text
    nonce = ch.json()["nonce"]
    body = {"did": did, "public_key": jwk, "nonce": nonce,
            "signature": _sign(priv, did, nonce), "display_name": display_name}
    return client.post("/api/auth/did/login", json=body), jwk, did, nonce


def test_did_is_deterministic_and_content_addressed():
    _, jwk = _keypair()
    a, b = did_auth.did_from_jwk(jwk), did_auth.did_from_jwk(dict(jwk))
    assert a == b and a.startswith("did:wb:") and len(a) == len("did:wb:") + 22


def test_login_issues_session(client):
    r, jwk, did, _ = _login(client)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["did"] == did and data["token"]
    me = client.get("/api/auth/me", headers={"Authorization": "Bearer " + data["token"]})
    assert me.status_code == 200


def test_second_login_same_did_same_user_and_tenant(client):
    priv, jwk = _keypair()
    r1, _, did, _ = _login(client, priv, jwk)
    r2, _, did2, _ = _login(client, priv, jwk)
    assert r1.json()["user_id"] == r2.json()["user_id"]
    assert r1.json()["tenant_id"] == r2.json()["tenant_id"] == did_auth.tenant_id_for_did(did)
    assert did == did2
    assert r2.json()["is_new_identity"] is False


def test_nonce_is_single_use(client):
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    jwk = {"crv": "P-256", "kty": "EC",
           "x": _b64u(nums.x.to_bytes(32, "big")), "y": _b64u(nums.y.to_bytes(32, "big"))}
    did = did_auth.did_from_jwk(jwk)
    nonce = client.get("/api/auth/did/challenge", params={"did": did}).json()["nonce"]
    body = {"did": did, "public_key": jwk, "nonce": nonce, "signature": _sign(priv, did, nonce)}
    assert client.post("/api/auth/did/login", json=body).status_code == 200
    again = client.post("/api/auth/did/login", json=body)
    assert again.status_code == 401 and again.json()["detail"] == "invalid_or_expired_challenge"


def test_bad_signature_rejected(client):
    priv, jwk = _keypair()
    did = did_auth.did_from_jwk(jwk)
    nonce = client.get("/api/auth/did/challenge", params={"did": did}).json()["nonce"]
    other, _ = _keypair()
    body = {"did": did, "public_key": jwk, "nonce": nonce, "signature": _sign(other, did, nonce)}
    assert client.post("/api/auth/did/login", json=body).status_code == 401


def test_did_must_match_public_key(client):
    priv, jwk = _keypair()
    _, jwk2 = _keypair()
    other_did = did_auth.did_from_jwk(jwk2)
    nonce = client.get("/api/auth/did/challenge", params={"did": other_did}).json()["nonce"]
    body = {"did": other_did, "public_key": jwk, "nonce": nonce,
            "signature": _sign(priv, other_did, nonce)}
    r = client.post("/api/auth/did/login", json=body)
    assert r.status_code == 400 and r.json()["detail"] == "did_mismatch"


def test_did_tenant_endpoint(client):
    r, _, did, _ = _login(client)
    token = r.json()["token"]
    items = client.get("/api/auth/did/tenants", headers={"Authorization": "Bearer " + token}).json()["items"]
    assert any(i["did"] == did and i["tenant_id"] for i in items)
