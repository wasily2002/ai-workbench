"""P6-4 节点签名：`/node/*` 用 DID 私钥签请求，token 退化为可选。

为什么要有这一层
----------------
P6-1 已经让「密钥即身份」成立（`did:wb:<base64url(sha256(jwk))[:22]>`）。
节点之间的调用如果只靠一把共享 token，任何拿到 token 的人都能冒充任意节点。
这里让每个节点用**自己的 DID 私钥**签每次请求，对端用**公钥**验签，token 只保留
给浏览器/脚本这类拿不到私钥的调用方。

签名串（canonical，逐字节固定，避免歧义）
--------------------------------------
    wb-node-req:<METHOD>:<path?query>:<sha256(body) hex>:<ts>:<nonce>

- `METHOD` 大写；
- `path?query` 为原始请求目标（含前导 `/`，不含 host）；
- 空 body 的 sha256 用 `""` 的哈希；
- `ts` 为 Unix 秒，允许 ±300s 时钟偏移；
- `nonce` 随机串，服务端在 TTL 内拒绝重复（防重放）。

请求头
------
    X-WB-DID:   did:wb:xxxx
    X-WB-TS:    1766100000
    X-WB-NONCE: 8f3c…
    X-WB-SIG:   base64url(ES256 raw r||s 64B，DER 也接受)

失败一律 401，`detail` 给出 `unknown_did` / `missing_signature` / `bad_signature`
/ `clock_skew` / `replayed_nonce`。
"""
from __future__ import annotations

import hashlib
import threading
import time

from fastapi import HTTPException, Request

from app.config import settings
from app.db import get_conn
from app.did_auth import b64u_decode, verify_signature

SKEW_SECONDS = 300
NONCE_TTL_SECONDS = 300
_nonce_lock = threading.Lock()
_seen_nonces: dict[str, float] = {}


def _b64u(b: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def canonical_string(method: str, target: str, body: bytes, ts: str, nonce: str) -> bytes:
    digest = hashlib.sha256(body or b"").hexdigest()
    return f"wb-node-req:{method.upper()}:{target}:{digest}:{ts}:{nonce}".encode()


def _cleanup(now: float) -> None:
    dead = [k for k, exp in _seen_nonces.items() if exp < now]
    for k in dead:
        _seen_nonces.pop(k, None)


def _mark_nonce(did: str, nonce: str) -> bool:
    """首次见到返回 True；TTL 内重复返回 False。"""
    now = time.time()
    key = f"{did}:{nonce}"
    with _nonce_lock:
        _cleanup(now)
        if key in _seen_nonces:
            return False
        _seen_nonces[key] = now + NONCE_TTL_SECONDS
        return True


def _jwk_for(did: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT public_key_jwk FROM did_identities WHERE did=?", (did,)).fetchone()
        if row:
            conn.execute("UPDATE did_identities SET last_seen_at=datetime('now') WHERE did=?", (did,))
            conn.commit()
    if not row:
        return None
    import json
    try:
        return json.loads(row["public_key_jwk"])
    except Exception:
        return None


def _token_ok(request: Request) -> bool:
    expected = settings.WORKBENCH_API_TOKEN
    if not expected:
        return True
    lan = request.headers.get("x-lan-token")
    auth = request.headers.get("authorization", "")
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    return lan == expected or bearer == expected


async def node_guard(request: Request) -> dict:
    """`/node/*` 的鉴权依赖：DID 签名优先，其次共享 token，开发模式放行。"""
    did = request.headers.get("x-wb-did", "").strip()
    sig = request.headers.get("x-wb-sig", "").strip()

    if did and sig:
        ts = request.headers.get("x-wb-ts", "").strip()
        nonce = request.headers.get("x-wb-nonce", "").strip()
        if not ts or not nonce:
            raise HTTPException(401, "missing_signature")
        try:
            skew = abs(time.time() - int(ts))
        except ValueError:
            raise HTTPException(401, "clock_skew")
        if skew > SKEW_SECONDS:
            raise HTTPException(401, "clock_skew")
        jwk = _jwk_for(did)
        if not jwk:
            raise HTTPException(401, "unknown_did")
        body = await request.body()
        target = request.url.path + (("?" + request.url.query) if request.url.query else "")
        msg = canonical_string(request.method, target, body, ts, nonce)
        # verify_signature 的封装是按 wb-did-login 消息写死的，这里直接验原始消息
        if not _verify_raw(jwk, msg, sig):
            raise HTTPException(401, "bad_signature")
        if not _mark_nonce(did, nonce):
            raise HTTPException(401, "replayed_nonce")
        return {"mode": "did", "did": did}

    if not _token_ok(request):
        raise HTTPException(401, "missing_credentials")
    return {"mode": "token" if settings.WORKBENCH_API_TOKEN else "open", "did": None}


def _verify_raw(jwk: dict, msg: bytes, signature_b64u: str) -> bool:
    """ES256 验签任意消息（raw r||s 或 DER）。"""
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

        pub = ec.EllipticCurvePublicNumbers(
            int.from_bytes(b64u_decode(str(jwk["x"])), "big"),
            int.from_bytes(b64u_decode(str(jwk["y"])), "big"),
            ec.SECP256R1(),
        ).public_key()
        raw = b64u_decode(signature_b64u)
        der = (encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
               if len(raw) == 64 else raw)
        pub.verify(der, msg, ec.ECDSA(hashes.SHA256()))
        return True
    except Exception:
        return False


def sign_request(private_key, did: str, method: str, target: str, body: bytes = b"",
                 ts: str | None = None, nonce: str | None = None) -> dict:
    """给测试与 CLI 用：生成一组可直接塞进请求头的签名。"""
    import secrets
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    ts = str(int(time.time())) if ts is None else str(ts)
    nonce = nonce or secrets.token_hex(16)
    msg = canonical_string(method, target, body, ts, nonce)
    der = private_key.sign(msg, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return {"X-WB-DID": did, "X-WB-TS": ts, "X-WB-NONCE": nonce, "X-WB-SIG": _b64u(raw)}
