# app/providers/pay_alipay.py
"""支付宝支付适配器（D5：本期预留 + mock 验签）。

与 `app/providers/alipay.py` 的关系：后者是既有支付回调的真实 RSA2 验签链路（已上线）。
本文件是 v2.0 资料里约定的"下单 + 回调"适配器骨架，真实下单接口留在阶段三补齐。

真实适配器 TODO：
- TODO real adapter: 调支付宝 `alipay.trade.precreate` 下单，返回 qr_code；
- TODO real adapter: 用 `ALIPAY_PUBLIC_KEY` 验 sign，并校验 notify_time 与时间窗。
"""
import hashlib

from app.config import settings


def verify_callback(headers: dict, body: bytes):
    headers = headers or {}
    if settings.ALIPAY_PROVIDER == "mock":
        sig = headers.get("X-Mock-Signature", "")
        expected = hashlib.sha256(body + settings.MOCK_CALLBACK_SECRET.encode()).hexdigest()
        return sig == expected, {"parsed": "mock"}
    return False, {"error": "alipay_real_not_implemented"}


def create_payment(order: dict) -> dict:
    if settings.ALIPAY_PROVIDER == "mock":
        return {"provider": "mock", "pay_url": f"/mock-pay/{order.get('out_trade_no', '')}"}
    return {"error": "alipay_real_not_implemented"}
