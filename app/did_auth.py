"""DID 身份（P6）：本机密钥即身份，密码退化为可选兼容。

设计要点
--------
- 身份 = Ed25519/P-256 密钥对在本机（浏览器 IndexedDB 里不可导出的 CryptoKey）；
  节点只保存公钥，永不接触私钥。
- 登录 = 挑战-签名：服务端发 nonce（一次性、120s），客户端用私钥签
  ``wb-did-login:<did>:<nonce>``，服务端用公钥验签后签发会话 token。
- DID 由公钥派生（内容寻址）：``did:wb:<base64url(sha256(canonical_jwk))[:22]>``，
  同一公钥必然得到同一 DID，不需要任何注册机构。
- 空间由 DID 派生（P6-2）：租户 id = ``t_<sha256(did)[:8]>``，不再随机分配，
  换节点重新登录也还是同一片空间。

安全边界
--------
- nonce 一次性：校验通过即刻置 used，重放直接 401。
- 只接受 P-256 / ES256（WebCrypto 普遍支持），签名为 raw r||s（IEEE P1363）。
- 服务端不落私钥、不落明文密码；DID 用户的 users.password_hash 为不可用占位符。
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

BEIJING = timezone(timedelta(hours=8))
NONCE_TTL_SECONDS = 120
ALLOWED_ALGS = {"ES256"}
CANONICAL_FIELDS = ("crv", "kty", "x", "y")


def _now() -> datetime:
    return datetime.now(BEIJING)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64u_encode(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def canonical_jwk(jwk: dict) -> dict:
    """固定字段与顺序，保证客户端/服务端算出同一 DID。"""
    missing = [f for f in CANONICAL_FIELDS if not jwk.get(f)]
    if missing:
        raise ValueError(f"jwk_missing:{','.join(missing)}")
    return {f: str(jwk[f]) for f in CANONICAL_FIELDS}


def did_from_jwk(jwk: dict) -> str:
    canon = json.dumps(canonical_jwk(jwk), separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(canon.encode()).digest()
    return "did:wb:" + b64u_encode(digest)[:22]


def sign_payload(did: str, nonce: str) -> bytes:
    return f"wb-did-login:{did}:{nonce}".encode()


def verify_signature(jwk: dict, did: str, nonce: str, signature_b64u: str) -> bool:
    """验签：raw r||s（64B）或 DER 均可。"""
    try:
        canon = canonical_jwk(jwk)
        pub_numbers = ec.EllipticCurvePublicNumbers(
            int.from_bytes(b64u_decode(canon["x"]), "big"),
            int.from_bytes(b64u_decode(canon["y"]), "big"),
            ec.SECP256R1(),
        )
        pub = pub_numbers.public_key()
        raw = b64u_decode(signature_b64u)
        if len(raw) == 64:
            der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        else:
            der = raw  # 已经是 DER
        pub.verify(der, sign_payload(did, nonce), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def tenant_id_for_did(did: str) -> str:
    return "t_" + hashlib.sha256(did.encode()).hexdigest()[:8]


def issue_challenge(conn, did: str) -> dict:
    """生成一次性 nonce；顺手清理 1 小时前的过期挑战。"""
    now = _now()
    conn.execute("DELETE FROM did_challenges WHERE expires_at < ?",
                 (_fmt(now - timedelta(hours=1)),))
    nonce = secrets.token_hex(32)
    conn.execute(
        "INSERT INTO did_challenges(nonce, did, created_at, expires_at) VALUES (?,?,?,?)",
        (nonce, did, _fmt(now), _fmt(now + timedelta(seconds=NONCE_TTL_SECONDS))),
    )
    conn.commit()
    return {"did": did, "nonce": nonce, "alg": "ES256",
            "expires_in": NONCE_TTL_SECONDS,
            "message": sign_payload(did, nonce).decode()}


def consume_challenge(conn, did: str, nonce: str) -> bool:
    """校验并消费 nonce（原子置 used，防重放）。"""
    row = conn.execute(
        "SELECT did, expires_at, used FROM did_challenges WHERE nonce=?", (nonce,)).fetchone()
    if not row or row["did"] != did or row["used"]:
        return False
    if row["expires_at"] < _fmt(_now()):
        return False
    cur = conn.execute("UPDATE did_challenges SET used=1 WHERE nonce=? AND used=0", (nonce,))
    return cur.rowcount == 1


def _unique_username(conn, did: str) -> str:
    base = "did_" + did[-8:]
    name, i = base, 1
    while conn.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
        i += 1
        name = f"{base}{i}"
    return name


def ensure_user(conn, did: str, jwk: dict, display_name: str = "") -> tuple[int, bool]:
    """DID → 用户。首次见到该 DID 时建一条用户记录（无可用密码）。"""
    row = conn.execute("SELECT user_id FROM did_identities WHERE did=?", (did,)).fetchone()
    if row and row["user_id"]:
        return int(row["user_id"]), False
    username = _unique_username(conn, did)
    label = (display_name or "").strip() or f"用户{did[-4:]}"
    cur = conn.execute(
        "INSERT INTO users(username, password_hash, display_name) VALUES (?,?,?)",
        (username, "!did-no-password", label))
    uid = cur.lastrowid
    role = conn.execute("SELECT id FROM roles WHERE name='creator'").fetchone()
    if role:
        conn.execute("INSERT OR IGNORE INTO user_roles(user_id, role_id) VALUES (?,?)",
                     (uid, role["id"]))
    conn.execute(
        "INSERT INTO did_identities(did, public_key_jwk, user_id, display_name) VALUES (?,?,?,?) "
        "ON CONFLICT(did) DO UPDATE SET user_id=excluded.user_id, display_name=excluded.display_name",
        (did, json.dumps(canonical_jwk(jwk), separators=(",", ":")), uid, label))
    return uid, True


def ensure_did_tenant(conn, user_id: int, did: str) -> str:
    """空间由 DID 派生：同一身份在任何节点都是同一个 tenant_id。"""
    tenant_id = tenant_id_for_did(did)
    conn.execute(
        "INSERT OR IGNORE INTO tenants(id, name, plan_id, data_residency) VALUES (?,?, 'free', 'cn')",
        (tenant_id, f"{did[-8:]}_space"))
    conn.execute("INSERT OR IGNORE INTO tenant_members(tenant_id, user_id, role) VALUES (?,?, 'owner')",
                 (tenant_id, user_id))
    conn.execute(
        "INSERT INTO user_tenant_context(user_id, current_tenant_id) VALUES (?,?) "
        "ON CONFLICT(user_id) DO UPDATE SET current_tenant_id=excluded.current_tenant_id",
        (user_id, tenant_id))
    conn.execute(
        "INSERT OR IGNORE INTO subscriptions(tenant_id, plan_id, status, period_start, period_end) "
        "VALUES (?, 'free', 'active', datetime('now'), datetime('now','+30 days'))", (tenant_id,))
    conn.execute("INSERT OR REPLACE INTO did_tenants(did, tenant_id) VALUES (?,?)", (did, tenant_id))
    try:
        from app.world_library import ensure_default_library
        ensure_default_library(conn, tenant_id, user_id)
    except Exception:
        pass
    return tenant_id
