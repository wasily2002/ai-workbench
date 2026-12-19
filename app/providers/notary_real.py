"""公证/存证通道：mock 返回本地回执，real 需对接公证处接口。"""
import hashlib
import os
from datetime import datetime, timezone

from app.config import settings

REQUIRED_ENV = ("NOTARY_APP_ID", "NOTARY_APP_SECRET", "NOTARY_API_BASE")


def available():
    return settings.NOTARY_PROVIDER == "real" and all(os.getenv(k) for k in REQUIRED_ENV)


def notarize(pack_id, manifest_hash):
    if not available():
        return {"ok": True, "mode": "mock",
                "notary_cert_no": "NOTARY-" + hashlib.sha256(
                    f"{pack_id}:{manifest_hash}".encode()).hexdigest()[:12].upper(),
                "notary_hash": hashlib.sha256((manifest_hash or "").encode()).hexdigest(),
                "notarized_at": datetime.now(timezone.utc).isoformat()}
    return {"ok": False, "mode": "real", "reason": "real_notary_not_configured"}


def verify(cert_no, manifest_hash):
    if not available():
        return {"ok": True, "mode": "mock", "cert_no": cert_no}
    return {"ok": False, "mode": "real", "reason": "real_notary_not_configured"}
