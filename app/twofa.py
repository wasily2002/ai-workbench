"""两步验证（TOTP）：绑定、校验、关闭；备份码一次性消费。

备份码口径（2026-12-19 补）：
- 只存 sha256，明文只在签发时返回一次；
- 一次签发 8 枚，重新签发即作废此前未用过的旧码（轮换）；
- 消费是"条件更新"（used_at IS NULL），并发下同一枚码只有一次能成功；
- 关闭 2FA 时连同备份码一起清空，避免"关了又开"留下旧凭证。
"""
import hashlib
import secrets

import pyotp

from app.db import get_conn

BACKUP_CODE_COUNT = 8
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 去掉 I O 0 1，手抄不易错


def _secret(user_id):
    with get_conn() as conn:
        row = conn.execute("SELECT totp_secret, totp_enabled FROM users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return None, False
    return row["totp_secret"], bool(row["totp_enabled"])


def _hash_code(code):
    return hashlib.sha256(normalize(code).encode()).hexdigest()


def normalize(code):
    """备份码容错：去空格 / 连字符 / '-', 统一大写。"""
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def enroll(user_id):
    secret = pyotp.random_base32()
    with get_conn() as conn:
        conn.execute("UPDATE users SET totp_secret=?, totp_enabled=0 WHERE id=?", (secret, user_id))
        conn.commit()
        row = conn.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
    username = row["username"] if row else str(user_id)
    uri = pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="AI Workbench")
    return {"user_id": user_id, "secret": secret, "otpauth_url": uri}


def verify(user_id, code):
    secret, enabled = _secret(user_id)
    if not secret:
        return {"ok": False, "reason": "not_enrolled"}
    ok = pyotp.TOTP(secret).verify(code or "", valid_window=1)
    if ok and not enabled:
        with get_conn() as conn:
            conn.execute("UPDATE users SET totp_enabled=1 WHERE id=?", (user_id,))
            conn.commit()
    return {"ok": ok, "enabled": enabled or ok}


def disable(user_id, code=None):
    secret, enabled = _secret(user_id)
    if enabled and not verify(user_id, code)["ok"]:
        return {"ok": False, "reason": "invalid_code"}
    with get_conn() as conn:
        conn.execute("UPDATE users SET totp_secret=NULL, totp_enabled=0 WHERE id=?", (user_id,))
        conn.execute("DELETE FROM twofa_backup_codes WHERE user_id=?", (user_id,))
        conn.commit()
    return {"ok": True, "enabled": False}


def is_enabled(user_id):
    return _secret(user_id)[1]


def issue_backup_codes(user_id, count=BACKUP_CODE_COUNT):
    """签发一组备份码（明文只此一次返回），并作废此前未使用的旧码。"""
    if not is_enabled(user_id):
        return {"ok": False, "reason": "totp_not_enabled"}
    codes, rows = [], []
    for _ in range(count):
        raw = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        codes.append(f"{raw[:4]}-{raw[4:]}")
        rows.append((user_id, _hash_code(raw)))
    with get_conn() as conn:
        conn.execute("DELETE FROM twofa_backup_codes WHERE user_id=? AND used_at IS NULL", (user_id,))
        conn.executemany("INSERT INTO twofa_backup_codes(user_id, code_hash) VALUES (?,?)", rows)
        conn.execute("INSERT INTO audit_auth(user_id, action, ip, detail) VALUES (?,'backup_codes_issued','',?)",
                     (user_id, str(count)))
        conn.commit()
    return {"ok": True, "codes": codes, "count": count}


def consume_backup_code(user_id, code):
    """消费一枚备份码：条件更新保证一次性，返回剩余可用枚数。"""
    norm = normalize(code)
    if len(norm) < 6:
        return {"ok": False, "reason": "invalid_backup_code"}
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE twofa_backup_codes SET used_at=datetime('now') WHERE user_id=? AND code_hash=? AND used_at IS NULL",
            (user_id, _hash_code(norm)))
        used = cur.rowcount
        remaining = conn.execute(
            "SELECT COUNT(*) FROM twofa_backup_codes WHERE user_id=? AND used_at IS NULL", (user_id,)).fetchone()[0]
        if used:
            conn.execute("INSERT INTO audit_auth(user_id, action, ip, detail) VALUES (?,'backup_code_used','',?)",
                         (user_id, str(remaining)))
        conn.commit()
    if not used:
        return {"ok": False, "reason": "invalid_backup_code", "remaining": remaining}
    return {"ok": True, "remaining": remaining, "low": remaining <= 2}


def remaining_backup_codes(user_id):
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) FROM twofa_backup_codes WHERE user_id=? AND used_at IS NULL",
                            (user_id,)).fetchone()[0]


def backup_code(user_id):
    """兼容旧调用：签发单枚（不入库明文，等价于轮换一次性口令）。"""
    codes = issue_backup_codes(user_id, count=1)
    if not codes.get("ok"):
        return codes
    return {"backup_code": codes["codes"][0]}
