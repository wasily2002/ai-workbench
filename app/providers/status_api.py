"""服务商通道状态：让运维一眼看出当前是 mock 还是 real、凭据是否齐备。"""
from fastapi import APIRouter

from app.config import settings

router = APIRouter()


def _entry(provider, configured):
    return {"provider": provider, "mode": "real" if provider == "real" else "mock",
            "configured": bool(configured),
            "ready": provider != "real" or bool(configured)}


@router.get("/api/providers/status")
def providers_status():
    return {
        "alipay": _entry(settings.ALIPAY_PROVIDER,
                         settings.ALIPAY_APP_ID and settings.ALIPAY_PUBLIC_KEY),
        "wechat": _entry(settings.WECHAT_PROVIDER,
                         settings.WECHAT_MCH_ID and settings.WECHAT_APIV3_KEY),
        "esign": _entry(settings.ESIGN_PROVIDER, None),
        "invoice": _entry(settings.INVOICE_PROVIDER, None),
        "realname": _entry(settings.REALNAME_PROVIDER, None),
        "settlement": _entry(settings.SETTLEMENT_PROVIDER, None),
        "registration": _entry(settings.REGISTRATION_PROVIDER, None),
        "notary": _entry(settings.NOTARY_PROVIDER, None),
        "anchor": {"provider": "http" if settings.ANCHOR_URL else "mock",
                   "configured": bool(settings.ANCHOR_URL),
                   "ready": True},
    }
