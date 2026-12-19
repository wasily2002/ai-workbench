"""P0-1：支付回调幂等与订单状态推进（mock 通道）。"""
from datetime import datetime

from app.db import get_conn


def _notify_time():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def test_alipay_mock_callback_is_idempotent(client):
    client.post("/api/effects/install", json={"effect_id": "cb", "version": "1.0", "name": "cb"})
    o = client.post("/api/commerce/orders", json={
        "order_type": "effect", "ref_id": "cb", "buyer": "b", "seller": "s", "amount": "12.30"}).json()

    payload = {"out_trade_no": o["out_trade_no"], "trade_no": "CBTX001",
               "trade_status": "TRADE_SUCCESS", "total_amount": "12.30",
               "currency": "CNY", "notify_time": _notify_time()}

    r1 = client.post("/api/payments/callback/alipay", json=payload)
    assert r1.status_code == 200 and r1.text == "success"
    r2 = client.post("/api/payments/callback/alipay", json=payload)
    assert r2.status_code == 200 and r2.text == "success"

    order = client.get(f"/api/orders/{o['id']}").json()
    assert order["status"] == "paid"

    with get_conn() as conn:
        payments = conn.execute("SELECT COUNT(*) FROM payments WHERE order_id=?", (o["id"],)).fetchone()[0]
        snaps = conn.execute("SELECT COUNT(*) FROM compliance_snapshots WHERE order_id=?", (o["id"],)).fetchone()[0]
        licenses = conn.execute("SELECT COUNT(*) FROM effect_licenses WHERE order_id=?", (o["id"],)).fetchone()[0]
    assert payments == 1          # 回调幂等，不重复记账
    assert snaps == 1             # 快照只生成一次
    assert licenses == 1          # 许可只签发一次


def test_amount_mismatch_rejected(client):
    o = client.post("/api/commerce/orders", json={
        "order_type": "effect", "ref_id": "cb", "buyer": "b", "seller": "s", "amount": "5.00"}).json()
    r = client.post("/api/payments/callback/alipay", json={
        "out_trade_no": o["out_trade_no"], "trade_no": "CBTX002",
        "trade_status": "TRADE_SUCCESS", "total_amount": "99.00",
        "currency": "CNY", "notify_time": _notify_time()})
    assert r.status_code == 400
    assert "amount_mismatch" in r.text


def test_invoice_requires_paid_order(client):
    o = client.post("/api/commerce/orders", json={
        "order_type": "effect", "ref_id": "cb", "buyer": "b", "seller": "s", "amount": "7.00"}).json()
    r = client.post("/api/invoices/issue", json={"order_id": o["id"]})
    assert r.status_code == 400
    assert r.json()["detail"] == "order_not_paid"


def test_metrics_endpoint(client):
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "wb_requests_total" in r.text or "python_" in r.text
