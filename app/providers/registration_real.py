"""数据集登记通道：mock 本地生成登记号，real 需对接登记机构接口。"""
import hashlib
import os
import secrets

from app.config import settings

REQUIRED_ENV = ("REGISTRATION_APP_ID", "REGISTRATION_APP_SECRET", "REGISTRATION_API_BASE")


def available():
    return settings.REGISTRATION_PROVIDER == "real" and all(os.getenv(k) for k in REQUIRED_ENV)


def submit(dataset_id, fingerprint, file_count, personal_info_included=False):
    if not available():
        registration_id = "REG-" + hashlib.sha256(
            f"{dataset_id}:{fingerprint}".encode()).hexdigest()[:16].upper()
        return {"ok": True, "mode": "mock", "status": "registered",
                "registration_id": registration_id,
                "authority": "mock-registry", "nonce": secrets.token_hex(4)}
    return {"ok": False, "mode": "real", "reason": "real_registration_not_configured"}


def query(registration_id):
    if not available():
        return {"ok": True, "mode": "mock", "registration_id": registration_id, "status": "registered"}
    return {"ok": False, "mode": "real", "reason": "real_registration_not_configured"}
