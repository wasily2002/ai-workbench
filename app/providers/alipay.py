import base64, json, os, urllib.parse
from datetime import datetime, timedelta, timezone
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

BEIJING = timezone(timedelta(hours=8))


def normalize_public_key(raw):
    raw = (raw or "").strip()
    if not raw: raise ValueError("empty public key")
    if "BEGIN PUBLIC KEY" in raw:
        body = raw.replace("-----BEGIN PUBLIC KEY-----", "").replace("-----END PUBLIC KEY-----", "")
        body = "".join(body.split())
    else:
        body = "".join(raw.split())
    lines = [body[i:i+64] for i in range(0, len(body), 64)]
    return "-----BEGIN PUBLIC KEY-----\n" + "\n".join(lines) + "\n-----END PUBLIC KEY-----\n"


def parse_callback_body(body, content_type):
    ct = (content_type or "").lower()
    if "application/x-www-form" in ct:
        return dict(urllib.parse.parse_qsl(body.decode("utf-8"), keep_blank_values=False))
    if "application/json" in ct:
        return json.loads(body.decode("utf-8"))
    try: return dict(urllib.parse.parse_qsl(body.decode("utf-8"), keep_blank_values=False))
    except Exception: return json.loads(body.decode("utf-8"))


def _sign_content(params):
    items = sorted((k, v) for k, v in params.items()
                   if k not in ("sign", "sign_type") and v not in (None, ""))
    return "&".join(f"{k}={v}" for k, v in items)


def verify_signature(params, public_key_raw, sign_type="RSA2"):
    sign = params.get("sign")
    if not sign: return False
    sign_type = params.get("sign_type", sign_type)
    content = _sign_content(params).encode("utf-8")
    pem = normalize_public_key(public_key_raw)
    try:
        pub = serialization.load_pem_public_key(pem.encode("utf-8"))
        pub.verify(base64.b64decode(sign), content, padding.PKCS1v15(),
                   hashes.SHA256() if sign_type == "RSA2" else hashes.SHA1())
        return True
    except Exception: return False


def parse_notify_time(params):
    raw = params.get("notify_time") or params.get("gmt_payment")
    if not raw: return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try: return datetime.strptime(raw, fmt).replace(tzinfo=BEIJING)
        except ValueError: continue
    return None


def check_time_window(params, max_skew_seconds):
    t = parse_notify_time(params)
    if t is None: return False, "missing_notify_time"
    if abs((datetime.now(BEIJING) - t).total_seconds()) > max_skew_seconds:
        return False, "time_skew_exceeded"
    return True, "ok"


def check_merchant(params, expected_app_id, expected_seller_id):
    if expected_app_id and params.get("app_id") != expected_app_id:
        return False, "app_id_mismatch"
    if expected_seller_id and params.get("seller_id") != expected_seller_id:
        return False, "seller_id_mismatch"
    return True, "ok"


def check_amount(params, expected_amount, expected_currency="CNY"):
    total = params.get("total_amount")
    if total is None: return False, "missing_total_amount"
    try:
        if round(float(total), 2) != round(float(expected_amount), 2):
            return False, "amount_mismatch"
    except Exception: return False, "amount_parse_error"
    cur = params.get("currency") or expected_currency
    if cur != expected_currency: return False, "currency_mismatch"
    return True, "ok"


def map_trade_status(status):
    return {"TRADE_SUCCESS": "paid", "TRADE_FINISHED": "paid",
            "WAIT_BUYER_PAY": "pending", "TRADE_CLOSED": "closed",
            "TRADE_PENDING": "pending"}.get(status or "", "unknown")
