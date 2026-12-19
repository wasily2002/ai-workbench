"""未成年人保护（P1-6）：年龄判定、监护人同意、交易与结算限制。"""
import hashlib
from datetime import date, datetime

from app.db import get_conn

MINOR_AGE = 18
GUARDIAN_CONSENT_TEXT = ("本人为未成年人监护人，已阅读并同意《未成年人保护条款》，"
                         "同意被监护人使用本平台并对其交易行为承担监护责任。")


def age_of(birthdate):
    if not birthdate:
        return None
    try:
        b = datetime.strptime(birthdate[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    today = date.today()
    return today.year - b.year - ((today.month, today.day) < (b.month, b.day))


def is_minor(birthdate):
    age = age_of(birthdate)
    return None if age is None else age < MINOR_AGE


def set_birthdate(user_id, birthdate):
    with get_conn() as conn:
        minor = is_minor(birthdate)
        conn.execute("UPDATE users SET birthdate=?, is_minor=? WHERE id=?",
                     (birthdate, 1 if minor else 0, user_id))
        conn.commit()
    return {"user_id": user_id, "birthdate": birthdate, "is_minor": bool(minor)}


def record_guardian_consent(user_id, guardian_name, guardian_id_hash, guardian_contact):
    text_hash = hashlib.sha256(GUARDIAN_CONSENT_TEXT.encode()).hexdigest()
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO guardian_consents(user_id, guardian_name, guardian_id_hash, guardian_contact, consent_text_hash)
               VALUES (?,?,?,?,?)""",
            (user_id, guardian_name, guardian_id_hash, guardian_contact, text_hash))
        conn.execute("UPDATE users SET guardian_consent_at=datetime('now') WHERE id=?", (user_id,))
        conn.commit()
    return {"id": cur.lastrowid, "consent_text_hash": text_hash}


def guardian_verified(user_id):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM guardian_consents WHERE user_id=? AND revoked_at IS NULL",
                           (user_id,)).fetchone()
    return bool(row)


def can_trade(user_id):
    """未成年人未获监护人同意不得下单 / 收款。"""
    with get_conn() as conn:
        u = conn.execute("SELECT is_minor FROM users WHERE id=?", (user_id,)).fetchone()
    if not u or not u["is_minor"]:
        return True, "ok"
    if guardian_verified(user_id):
        return True, "guardian_consent_ok"
    return False, "minor_guardian_consent_required"


def require_can_trade(user_id):
    from fastapi import HTTPException
    ok, reason = can_trade(user_id)
    if not ok:
        raise HTTPException(403, reason)


def revoke_consent(user_id):
    with get_conn() as conn:
        conn.execute("UPDATE guardian_consents SET revoked_at=datetime('now') WHERE user_id=? AND revoked_at IS NULL",
                     (user_id,))
        conn.commit()
    return {"user_id": user_id, "status": "revoked"}
