# app/providers/pay_wechat.py
"""微信支付适配器（D5：本期预留 + mock 验签）。

与 `app/providers/wechat.py` 的关系：后者是既有 APIv3 回调验签链路（已上线）。
本文件是 v2.0 资料里约定的"下单 + 回调"适配器骨架。

真实适配器 TODO：
- TODO real adapter: 调微信 `v3/pay/transactions/native` 下单，返回 code_url；
- TODO real adapter: 校验 Wechatpay-Signature / Timestamp / Nonce 三件套。
"""
import hashlib

from app.config import settings


def verify_callback(headers: dict, body: bytes):
    headers = headers or {}
    if settings.WECHAT_PROVIDER == "mock":
        sig = headers.get("X-Mock-Signature", "")
        expected = hashlib.sha256(body + settings.MOCK_CALLBACK_SECRET.encode()).hexdigest()
        return sig == expected, {"parsed": "mock"}
    return False, {"error": "wechat_real_not_implemented"}


def create_payment(order: dict) -> dict:
    if settings.WECHAT_PROVIDER == "mock":
        return {"provider": "mock", "pay_url": f"/mock-pay/{order.get('out_trade_no', '')}"}
    return {"error": "wechat_real_not_implemented"}
