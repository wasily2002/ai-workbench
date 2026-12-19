"""P6-6 节点身份：本机一把 P-256 私钥，用于给账本事件签名。

密钥放哪
--------
`<WORKBENCH_WORKSPACE>/node_key.pem`（默认 `~/.ai-workbench/node_key.pem`），首次使用自动生成，
POSIX 上 chmod 600。可用 `WORKBENCH_NODE_KEY_PATH` 覆盖（多节点同机跑时各自指定）。

为什么节点自己也要一把密钥
--------------------------
DID 私钥在用户浏览器里、不可导出，节点替用户签不了名。但"这条账本记录是我这个节点写/背书的"
是节点层面的声明，需要节点自己的密钥。DID 依旧由公钥派生（`did:wb:…`），所以：
- 不需要注册中心：谁拿到公钥就能验证，且能独立算出同一个 DID；
- 换节点只需换一把文件，历史签名仍可验。
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
import threading
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

from app.config import settings
from app.did_auth import b64u_decode, b64u_encode

_lock = threading.Lock()
_cache: dict = {}


def key_path() -> str:
    p = os.getenv("WORKBENCH_NODE_KEY_PATH") or os.path.join(settings.WORKBENCH_WORKSPACE, "node_key.pem")
    return os.path.expanduser(p)


def _generate() -> ec.EllipticCurvePrivateKey:
    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(serialization.Encoding.PEM,
                            serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    path = key_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(pem)
    try:
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    os.replace(tmp, path)
    return key


def load_key():
    """返回本节点私钥（不存在则生成）。"""
    path = key_path()
    st = os.stat(path) if os.path.exists(path) else None
    sig = (path, st.st_mtime if st else 0, st.st_size if st else 0)
    hit = _cache.get("k")
    if hit and hit[0] == sig:
        return hit[1]
    with _lock:
        hit = _cache.get("k")
        if hit and hit[0] == sig:
            return hit[1]
        if not os.path.exists(path):
            key = _generate()
        else:
            with open(path, "rb") as f:
                key = serialization.load_pem_private_key(f.read(), password=None)
        st = os.stat(path)
        _cache["k"] = ((path, st.st_mtime, st.st_size), key)
        return key


def public_jwk(key=None) -> dict:
    key = key or load_key()
    n = key.public_key().public_numbers()
    return {"crv": "P-256", "kty": "EC",
            "x": b64u_encode(n.x.to_bytes(32, "big")),
            "y": b64u_encode(n.y.to_bytes(32, "big"))}


def node_did() -> str:
    from app.did_auth import did_from_jwk
    return did_from_jwk(public_jwk())


def event_message(world_id: str, seq: int, event_hash: str) -> bytes:
    return f"wb-event:{world_id}:{seq}:{event_hash}".encode()


def sign_event(world_id: str, seq: int, event_hash: str) -> str:
    key = load_key()
    der = key.sign(event_message(world_id, seq, event_hash), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    return b64u_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def verify_event(jwk: dict | None, world_id: str, seq: int, event_hash: str,
                 signature_b64u: str) -> bool:
    if not jwk or not signature_b64u:
        return False
    try:
        pub = ec.EllipticCurvePublicNumbers(
            int.from_bytes(b64u_decode(str(jwk["x"])), "big"),
            int.from_bytes(b64u_decode(str(jwk["y"])), "big"),
            ec.SECP256R1()).public_key()
        raw = b64u_decode(signature_b64u)
        der = (encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
               if len(raw) == 64 else raw)
        pub.verify(der, event_message(world_id, seq, event_hash), ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


def sign_request_headers(method: str, target: str, body: bytes = b"") -> dict:
    """给 `app.node_auth.node_guard` 用的请求头（本节点身份）。"""
    from app.node_auth import sign_request
    return sign_request(load_key(), node_did(), method, target, body,
                        ts=str(int(time.time())), nonce=secrets.token_hex(16))
