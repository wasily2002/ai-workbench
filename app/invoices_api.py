# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""开票与红冲 API（P1-2）。INVOICE_PROVIDER=mock 时本地生成发票号与 PDF 占位。"""
import hashlib
import os
import secrets

from fastapi import APIRouter, HTTPException

from app.config import settings
from app.db import get_conn, DB_PATH

router = APIRouter()
INVOICE_DIR = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "exports", "invoices"))
TAX_RATE = 0.06


@router.get("/api/invoices")
def list_invoices(limit: int = 100):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM invoices ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]


@router.post("/api/invoices/issue")
def issue_invoice(body: dict):
    order_id = int(body["order_id"])
    with get_conn() as conn:
        order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, "order_not_found")
        if order["status"] != "paid":
            raise HTTPException(400, "order_not_paid")
        existing = conn.execute("SELECT * FROM invoices WHERE order_id=? AND status='issued'", (order_id,)).fetchone()
        if existing:
            return {"invoice_id": existing["id"], "invoice_no": existing["invoice_no"], "idempotent": True}
        amount = float(order["amount"])
        tax = round(amount * TAX_RATE / (1 + TAX_RATE), 2)
        invoice_no = f"INV{secrets.token_hex(6).upper()}"
        os.makedirs(INVOICE_DIR, exist_ok=True)
        pdf_path = os.path.join(INVOICE_DIR, f"{invoice_no}.txt")
        with open(pdf_path, "w", encoding="utf-8") as f:
            f.write(f"AI Workbench 电子发票（{settings.INVOICE_PROVIDER}）\n"
                    f"发票号：{invoice_no}\n订单：{order['out_trade_no']}\n"
                    f"购买方：{order['buyer']}\n金额：{amount} CNY（含税，税率 {TAX_RATE:.0%}）\n")
        cur = conn.execute(
            """INSERT INTO invoices(order_id, invoice_no, type, amount, tax, pdf_url, status)
               VALUES (?,?,?,?,?,?, 'issued')""",
            (order_id, invoice_no, body.get("type", "normal"), amount, tax, pdf_path))
        conn.commit()
    return {"invoice_id": cur.lastrowid, "invoice_no": invoice_no, "amount": amount, "tax": tax,
            "pdf_url": pdf_path}


@router.post("/api/invoices/{invoice_id}/red-flush")
def red_flush(invoice_id: int, body: dict | None = None):
    reason = (body or {}).get("reason", "manual")
    with get_conn() as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
        if not inv:
            raise HTTPException(404, "invoice_not_found")
        if inv["status"] == "red_flushed":
            return {"invoice_id": invoice_id, "status": "red_flushed", "idempotent": True}
        red_no = f"RED-{inv['invoice_no']}"
        conn.execute(
            """UPDATE invoices SET status='red_flushed', red_flush_no=?, red_flushed_at=datetime('now'),
               red_flush_reason=? WHERE id=?""", (red_no, reason, invoice_id))
        conn.commit()
    return {"invoice_id": invoice_id, "status": "red_flushed", "red_flush_no": red_no}


@router.get("/api/invoices/{invoice_id}/verify")
def verify_invoice(invoice_id: int):
    with get_conn() as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not inv:
        raise HTTPException(404, "invoice_not_found")
    digest = hashlib.sha256(f"{inv['invoice_no']}:{inv['order_id']}:{inv['amount']}".encode()).hexdigest()
    return {"invoice_no": inv["invoice_no"], "status": inv["status"], "digest": digest,
            "red_flush_no": inv["red_flush_no"]}
