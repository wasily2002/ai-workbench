"""真实开票通道（预留）。未配置凭据时降级 mock。"""
import os

from app.config import settings

REQUIRED_ENV = ("INVOICE_APP_ID", "INVOICE_APP_SECRET", "INVOICE_TAX_NO")


def available():
    return settings.INVOICE_PROVIDER == "real" and all(os.getenv(k) for k in REQUIRED_ENV)


def issue(order):
    if not available():
        return {"ok": False, "mode": "mock_fallback", "reason": "invoice_credentials_missing"}
    return {"ok": False, "mode": "real", "reason": "real_invoice_not_configured",
            "order_id": order.get("id")}


def red_flush(invoice_no, reason=""):
    if not available():
        return {"ok": False, "mode": "mock_fallback", "reason": "invoice_credentials_missing"}
    return {"ok": False, "mode": "real", "reason": "real_invoice_not_configured",
            "invoice_no": invoice_no, "reason_detail": reason}
