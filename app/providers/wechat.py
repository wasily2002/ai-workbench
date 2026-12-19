import base64, json, time
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TIME_SKEW = 300


def verify_signature(body, headers, platform_cert_pem):
    ts = headers.get("wechatpay-timestamp")
    nonce = headers.get("wechatpay-nonce")
    sig = headers.get("wechatpay-signature")
    if not (ts and nonce and sig): return False, "missing_headers"
    try:
        if abs(int(time.time()) - int(ts)) > TIME_SKEW: return False, "time_skew"
    except Exception: return False, "bad_timestamp"
    msg = f"{ts}\n{nonce}\n{body.decode('utf-8')}\n".encode("utf-8")
    try:
        from cryptography import x509
        cert = x509.load_pem_x509_certificate(platform_cert_pem.encode("utf-8"))
        cert.public_key().verify(base64.b64decode(sig), msg, padding.PKCS1v15(), hashes.SHA256())
        return True, "ok"
    except Exception as e: return False, f"signature_invalid:{e}"


def decrypt_resource(ciphertext_b64, nonce, associated_data, apiv3_key):
    aesgcm = AESGCM(apiv3_key.encode("utf-8"))
    pt = aesgcm.decrypt(nonce.encode("utf-8"), base64.b64decode(ciphertext_b64),
                        (associated_data or "").encode("utf-8"))
    return json.loads(pt.decode("utf-8"))


def parse_callback(body, headers, platform_cert_pem, apiv3_key):
    ok, reason = verify_signature(body, headers, platform_cert_pem)
    if not ok: raise ValueError(reason)
    raw = json.loads(body.decode("utf-8"))
    res = raw.get("resource") or {}
    data = decrypt_resource(res.get("ciphertext",""), res.get("nonce",""),
                            res.get("associated_data",""), apiv3_key)
    amount = data.get("amount") or {}
    return {"event_type": raw.get("event_type"), "out_trade_no": data.get("out_trade_no"),
            "transaction_id": data.get("transaction_id"), "trade_state": data.get("trade_state"),
            "amount": round(amount.get("total", 0) / 100.0, 2),
            "currency": amount.get("currency", "CNY"),
            "appid": data.get("appid"), "mchid": data.get("mchid")}


def map_trade_state(state):
    return {"SUCCESS": "paid", "REFUND": "refunded", "NOTPAY": "pending",
            "CLOSED": "closed", "REVOKED": "closed", "USERPAYING": "pending",
            "PAYERROR": "failed"}.get(state or "", "unknown")
