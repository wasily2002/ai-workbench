"""真实电子签通道（预留）。未配置凭据时自动降级到本地 mock 签名。"""
import os

from app.config import settings

REQUIRED_ENV = ("ESIGN_APP_ID", "ESIGN_APP_SECRET", "ESIGN_API_BASE")


def available():
    if settings.ESIGN_PROVIDER != "real":
        return False
    return all(os.getenv(k) for k in REQUIRED_ENV)


def create_flow(contract_id, contract_hash, signer=""):
    if not available():
        return {"ok": False, "mode": "mock_fallback", "reason": "esign_credentials_missing"}
    return {"ok": False, "mode": "real", "reason": "real_esign_not_configured",
            "contract_id": contract_id, "contract_hash": contract_hash}


def query_status(flow_id):
    if not available():
        return {"ok": False, "mode": "mock_fallback", "status": "unknown"}
    return {"ok": False, "mode": "real", "reason": "real_esign_not_configured", "flow_id": flow_id}


def download_cert(flow_id):
    if not available():
        return {"ok": False, "reason": "esign_credentials_missing"}
    return {"ok": False, "reason": "real_esign_not_configured", "flow_id": flow_id}
