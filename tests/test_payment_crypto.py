"""P0-1 支付细节：支付宝裸 base64 公钥兼容 / 时间窗拒绝 / 微信证书回调。

三条都走真实路由（PROVIDER 临时切 real），保证"接真实通道时"的代码路径被覆盖。
"""
import base64
import datetime as dt
import json
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID

from app.config import settings
from app.db import get_conn
from app.providers import alipay as alipay_p


def _rsa():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return key, pub_pem


def _bare(pub_pem):
    return "".join(pub_pem.replace("-----BEGIN PUBLIC KEY-----", "")
                   .replace("-----END PUBLIC KEY-----", "").split())


def _signed_form(key, params):
    content = alipay_p._sign_content(params)
    sig = key.sign(content.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    body = dict(params)
    body["sign"] = base64.b64encode(sig).decode()
    body["sign_type"] = "RSA2"
    return body


def _order(client, amount="9.90"):
    r = client.post("/api/commerce/orders", json={"order_type": "effect", "ref_id": "demo",
                                                  "buyer": "b", "seller": "s", "amount": amount})
    return r.json()


def _notify(out_trade_no, trade_no, amount="9.90", minutes_ago=0):
    t = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))) - dt.timedelta(minutes=minutes_ago)
    return {"out_trade_no": out_trade_no, "trade_no": trade_no, "total_amount": amount,
            "currency": "CNY", "trade_status": "TRADE_SUCCESS", "app_id": "app-test",
            "seller_id": "seller-test", "notify_time": t.strftime("%Y-%m-%d %H:%M:%S")}


def test_alipay_bare_base64_key(client, monkeypatch):
    """支付宝后台导出的是裸 base64 公钥（无 PEM 头），必须能验签通过。"""
    key, pub_pem = _rsa()
    monkeypatch.setattr(settings, "ALIPAY_PROVIDER", "real")
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", _bare(pub_pem))
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "app-test")
    monkeypatch.setattr(settings, "ALIPAY_SELLER_ID", "seller-test")

    order = _order(client)
    body = _signed_form(key, _notify(order["out_trade_no"], "ALI-BARE-1"))
    r = client.post("/api/payments/callback/alipay", data=body)
    assert r.status_code == 200, r.text
    assert r.text == "success"
    with get_conn() as conn:
        row = conn.execute("SELECT status FROM orders WHERE out_trade_no=?", (order["out_trade_no"],)).fetchone()
    assert row["status"] == "paid"


def test_alipay_time_skew_rejected(client, monkeypatch):
    """notify_time 超出窗口（默认 300s）必须拒绝，防止重放。"""
    key, pub_pem = _rsa()
    monkeypatch.setattr(settings, "ALIPAY_PROVIDER", "real")
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", pub_pem)
    monkeypatch.setattr(settings, "CALLBACK_MAX_SKEW_SECONDS", 300)

    order = _order(client)
    stale = _signed_form(key, _notify(order["out_trade_no"], "ALI-STALE-1", minutes_ago=30))
    r = client.post("/api/payments/callback/alipay", data=stale)
    assert r.status_code == 400
    assert "time_skew_exceeded" in r.text
    with get_conn() as conn:
        row = conn.execute("SELECT status FROM orders WHERE out_trade_no=?", (order["out_trade_no"],)).fetchone()
    assert row["status"] != "paid"


def _platform_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "wechatpay-test")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=365))
            .sign(key, hashes.SHA256()))
    return key, cert.public_bytes(serialization.Encoding.PEM).decode()


def test_wechat_cert_callback_success(client, monkeypatch):
    """微信支付 v3：平台证书验签 + APIv3 密钥 AES-GCM 解密 → 订单置 paid。"""
    key, cert_pem = _platform_cert()
    apiv3_key = "0123456789abcdef0123456789abcdef"  # 32 字节
    monkeypatch.setattr(settings, "WECHAT_PROVIDER", "real")
    monkeypatch.setattr(settings, "WECHAT_PLATFORM_CERT", cert_pem)
    monkeypatch.setattr(settings, "WECHAT_APIV3_KEY", apiv3_key)
    monkeypatch.setattr(settings, "WECHAT_MCH_ID", "")

    order = _order(client)
    plain = {"out_trade_no": order["out_trade_no"], "transaction_id": "WX-TX-1",
             "trade_state": "SUCCESS", "amount": {"total": 990, "currency": "CNY"},
             "mchid": "mch-test", "appid": "app-test"}
    nonce, aad = "nonce1234567", "transaction"
    ct = AESGCM(apiv3_key.encode()).encrypt(nonce.encode(), json.dumps(plain).encode(), aad.encode())
    payload = {"id": "evt-1", "event_type": "TRANSACTION.SUCCESS",
               "resource": {"ciphertext": base64.b64encode(ct).decode(), "nonce": nonce,
                            "associated_data": aad}}
    raw = json.dumps(payload).encode()
    ts = str(int(time.time()))
    sig = key.sign(f"{ts}\nnonce-abc\n{raw.decode()}\n".encode(), padding.PKCS1v15(), hashes.SHA256())
    headers = {"content-type": "application/json", "wechatpay-timestamp": ts,
               "wechatpay-nonce": "nonce-abc",
               "wechatpay-signature": base64.b64encode(sig).decode()}

    r = client.post("/api/payments/callback/wechat", content=raw, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "SUCCESS"
    with get_conn() as conn:
        row = conn.execute("SELECT status FROM orders WHERE out_trade_no=?", (order["out_trade_no"],)).fetchone()
    assert row["status"] == "paid"
