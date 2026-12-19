"""实名认证通道：mock 走本地加盐哈希，real 需配置服务商凭据。"""
import hashlib
import os
import secrets

from app.config import settings
from app.crypto import encrypt, hash_id, mask_id

REQUIRED_ENV = ("REALNAME_APP_ID", "REALNAME_APP_SECRET", "REALNAME_API_BASE")


def available():
    return settings.REALNAME_PROVIDER == "real" and all(os.getenv(k) for k in REQUIRED_ENV)


def verify(name, id_number, consent_given=True):
    if not consent_given:
        return {"ok": False, "reason": "consent_required"}
    if available():
        return {"ok": False, "reason": "real_realname_not_configured"}
    salt = os.getenv("REALNAME_SALT", "")
    return {
        "ok": True,
        "mode": "mock",
        "provider_tx_id": "mock-" + secrets.token_hex(8),
        "name_masked": (name or "")[0:1] + "**" if name else "",
        "id_hash": hash_id(id_number or "", salt),
        "id_number_enc": encrypt(id_number or ""),
        "masked_id": mask_id(id_number or ""),
    }


def verify_callback(payload):
    """真实通道的异步回调校验；mock 通道恒为真。"""
    if not available():
        return {"ok": True, "mode": "mock"}
    return {"ok": False, "reason": "real_realname_not_configured",
            "signature_ok": bool(payload.get("sign"))}


def hash_id_value(value, salt=""):
    return hashlib.sha256((salt + (value or "")).encode()).hexdigest()
