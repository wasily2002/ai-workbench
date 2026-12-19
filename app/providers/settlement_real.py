"""分账通道：mock 生成确定性批次号，real 需配置资金通道凭据。"""
import os

from app.config import settings

REQUIRED_ENV = ("SETTLEMENT_APP_ID", "SETTLEMENT_APP_SECRET", "SETTLEMENT_API_BASE")


def available():
    return settings.SETTLEMENT_PROVIDER == "real" and all(os.getenv(k) for k in REQUIRED_ENV)


def submit(order_id, splits):
    if not available():
        batch_id = f"mock-batch-{order_id}"
        return {"mode": "mock", "status": "submitted", "batch_id": batch_id,
                "tx_ids": [f"mock-tx-{order_id}-{i}" for i in range(len(splits))]}
    return {"mode": "real", "status": "rejected", "reason": "real_settlement_not_configured"}


def query(batch_id):
    if not available():
        return {"mode": "mock", "batch_id": batch_id, "status": "submitted", "total": None}
    return {"mode": "real", "batch_id": batch_id, "reason": "real_settlement_not_configured"}
