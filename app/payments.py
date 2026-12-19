# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
import functools
import time

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, JSONResponse
from app.config import settings
from app.db import get_conn
from app import metrics
from app.providers import alipay as alipay_p
from app.providers import wechat as wechat_p

router = APIRouter()


def timed_callback(provider: str):
    """E 阶段：支付回调耗时打点（含异常路径）。"""

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return await fn(*args, **kwargs)
            finally:
                metrics.PAY_CALLBACK.labels(provider=provider).observe(time.perf_counter() - t0)
        return wrapper
    return deco


@router.post("/api/payments/callback/alipay")
@timed_callback("alipay")
async def alipay_callback(request: Request):
    body = await request.body()
    ct = request.headers.get("content-type", "")
    params = alipay_p.parse_callback_body(body, ct)
    if settings.ALIPAY_PROVIDER != "mock":
        if not alipay_p.verify_signature(params, settings.ALIPAY_PUBLIC_KEY):
            return PlainTextResponse("fail", status_code=400)
        ok, reason = alipay_p.check_merchant(params, settings.ALIPAY_APP_ID, settings.ALIPAY_SELLER_ID)
        if not ok: return PlainTextResponse(f"fail:{reason}", status_code=400)
        ok, reason = alipay_p.check_time_window(params, settings.CALLBACK_MAX_SKEW_SECONDS)
        if not ok: return PlainTextResponse(f"fail:{reason}", status_code=400)
    out_trade_no = params.get("out_trade_no") or ""
    with get_conn() as conn:
        order = conn.execute("SELECT id, amount, currency, status FROM orders WHERE out_trade_no=?",
                             (out_trade_no,)).fetchone()
        if not order: return PlainTextResponse("fail:order_not_found", status_code=404)
        ok, reason = alipay_p.check_amount(params, order["amount"], order["currency"])
        if not ok: return PlainTextResponse(f"fail:{reason}", status_code=400)
        trade_no = params.get("trade_no") or ""
        existing = conn.execute("SELECT id, status FROM payments WHERE order_id=? AND provider_trade_no=?",
                                (order["id"], trade_no)).fetchone()
        new_status = alipay_p.map_trade_status(params.get("trade_status", ""))
        if existing and existing["status"] == "paid": return PlainTextResponse("success")
        if existing:
            conn.execute("UPDATE payments SET status=?, raw_callback=?, updated_at=datetime('now') WHERE id=?",
                         (new_status, body.decode("utf-8", errors="replace"), existing["id"]))
            payment_id = existing["id"]
        else:
            cur = conn.execute(
                "INSERT INTO payments(order_id, provider, provider_trade_no, status, amount, raw_callback) VALUES (?, 'alipay', ?, ?, ?, ?)",
                (order["id"], trade_no, new_status, order["amount"], body.decode("utf-8", errors="replace")))
            payment_id = cur.lastrowid
        if new_status == "paid" and order["status"] != "paid":
            conn.execute("UPDATE orders SET status='paid', paid_at=datetime('now') WHERE id=?", (order["id"],))
            metrics.ORDER_SUCCESS.labels(kind="order_paid").inc()
            from app.licenses import issue_license_for_order
            issue_license_for_order(conn, order["id"])
            conn.commit()
            try:
                from app.snapshots import create_compliance_snapshot
                create_compliance_snapshot(conn, order["id"], payment_id); conn.commit()
            except Exception: pass
        else:
            conn.commit()
    return PlainTextResponse("success")


@router.post("/api/payments/callback/wechat")
@timed_callback("wechat")
async def wechat_callback(request: Request):
    body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    try:
        if settings.WECHAT_PROVIDER == "mock":
            # mock 通道：明文 JSON（不做签名与解密），便于本地联调
            raw = json.loads(body.decode("utf-8"))
            node = raw.get("resource_plain") or raw
            amount = node.get("amount") or {}
            if "total" in amount:  # 微信以"分"为单位
                amt = round(float(amount["total"]) / 100.0, 2)
            else:
                amt = float(node.get("total_amount", 0))
            data = {"out_trade_no": node.get("out_trade_no"), "transaction_id": node.get("transaction_id"),
                    "trade_state": node.get("trade_state", "SUCCESS"), "amount": amt,
                    "currency": amount.get("currency", "CNY"),
                    "mchid": node.get("mchid", ""), "appid": node.get("appid", "")}
        else:
            data = wechat_p.parse_callback(body, headers, settings.WECHAT_PLATFORM_CERT, settings.WECHAT_APIV3_KEY)
    except ValueError as e:
        return JSONResponse({"code": "FAIL", "message": str(e)}, status_code=400)
    if settings.WECHAT_MCH_ID and data["mchid"] != settings.WECHAT_MCH_ID:
        return JSONResponse({"code": "FAIL", "message": "mchid_mismatch"}, status_code=400)
    out_trade_no = data.get("out_trade_no") or ""
    with get_conn() as conn:
        order = conn.execute("SELECT id, amount, currency, status FROM orders WHERE out_trade_no=?",
                             (out_trade_no,)).fetchone()
        if not order: return JSONResponse({"code": "FAIL", "message": "order_not_found"}, status_code=404)
        if round(float(order["amount"]), 2) != round(float(data["amount"]), 2):
            return JSONResponse({"code": "FAIL", "message": "amount_mismatch"}, status_code=400)
        new_status = wechat_p.map_trade_state(data.get("trade_state", ""))
        tx = data.get("transaction_id") or ""
        existing = conn.execute("SELECT id, status FROM payments WHERE order_id=? AND provider_trade_no=?",
                                (order["id"], tx)).fetchone()
        if existing and existing["status"] == "paid": return JSONResponse({"code": "SUCCESS"})
        if existing:
            conn.execute("UPDATE payments SET status=?, raw_callback=?, updated_at=datetime('now') WHERE id=?",
                         (new_status, body.decode("utf-8", errors="replace"), existing["id"]))
        else:
            conn.execute(
                "INSERT INTO payments(order_id, provider, provider_trade_no, status, amount, raw_callback) VALUES (?, 'wechat', ?, ?, ?, ?)",
                (order["id"], tx, new_status, order["amount"], body.decode("utf-8", errors="replace")))
        if new_status == "paid" and order["status"] != "paid":
            conn.execute("UPDATE orders SET status='paid', paid_at=datetime('now') WHERE id=?", (order["id"],))
            metrics.ORDER_SUCCESS.labels(kind="order_paid").inc()
            from app.licenses import issue_license_for_order
            issue_license_for_order(conn, order["id"])
            conn.commit()
        else:
            conn.commit()
    return JSONResponse({"code": "SUCCESS"})
