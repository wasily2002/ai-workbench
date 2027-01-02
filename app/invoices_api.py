# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""开票 / 红冲 / 验真接口（R247）。

业务内核在 `app/invoice_doc.py`（退款流程也复用它），这里只做 HTTP 形状与错误码映射：
- 404：订单/发票不存在
- 400：辖区未知、买方税号缺失、超单张开票限额、汇率缺失、红冲缺理由
- 409：重复开票、税额拆分不自洽
"""
import hashlib
import json

from fastapi import APIRouter, HTTPException

from app import invoice_doc
from app.db import get_conn
from app.tax_rules import TaxError

router = APIRouter()


def _http(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", "") or str(exc)
    if code in ("order_not_found", "invoice_not_found"):
        return HTTPException(404, code)
    if code in ("order_not_paid", "already_red_doc", "cn_red_flush_requires_reason"):
        return HTTPException(409 if code == "already_red_doc" else 400, code)
    return HTTPException(400, code)


@router.get("/api/invoices")
def list_invoices(limit: int = 100, jurisdiction: str = None, doc_type: str = None):
    sql = "SELECT * FROM invoices WHERE 1=1"
    args: list = []
    if jurisdiction:
        sql += " AND jurisdiction=?"; args.append(jurisdiction.upper())
    if doc_type:
        sql += " AND doc_type=?"; args.append(doc_type)
    sql += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    for r in rows:
        try:
            r["compliance"] = json.loads(r.get("compliance_json") or "{}")
        except Exception:
            r["compliance"] = {}
        r.pop("compliance_json", None)
    return rows


@router.post("/api/invoices/issue")
def issue_invoice(body: dict):
    """body: order_id, jurisdiction?, currency?, amount?, rate?, inclusive?,
    type?, buyer_name?, buyer_tax_id?, seller_tax_id?, cross_border?, buyer_is_business?"""
    order_id = int(body["order_id"])
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM invoices WHERE order_id=? AND status='issued' AND doc_type='blue'",
            (order_id,)).fetchone()
        if existing:
            return {"invoice_id": existing["id"], "invoice_no": existing["invoice_no"],
                    "idempotent": True}
        try:
            res = invoice_doc.issue(
                conn, order_id,
                jurisdiction=(body.get("jurisdiction") or "CN"),
                currency=body.get("currency"), amount=body.get("amount"),
                rate=body.get("rate"), inclusive=body.get("inclusive"),
                cross_border=bool(body.get("cross_border")),
                buyer_is_business=bool(body.get("buyer_is_business")),
                buyer_tax_id=str(body.get("buyer_tax_id") or ""),
                seller_tax_id=str(body.get("seller_tax_id") or ""),
                buyer_name=str(body.get("buyer_name") or ""),
                doc_type=str(body.get("type") or "electronic"))
        except TaxError as e:
            raise _http(e) from e
        except AssertionError:
            raise HTTPException(409, "tax_split_inconsistent") from None
        conn.commit()
    return res


@router.post("/api/invoices/{invoice_id}/red-flush")
def red_flush(invoice_id: int, body: dict | None = None):
    reason = ((body or {}).get("reason") or "").strip()
    with get_conn() as conn:
        try:
            res = invoice_doc.red_flush(conn, invoice_id, reason)
        except TaxError as e:
            raise _http(e) from e
        conn.commit()
    return res


@router.post("/api/invoices/{invoice_id}/void")
def void_invoice(invoice_id: int, body: dict | None = None):
    """作废（当月开错、未交付/未认证）。票号不复用，票面留档；已红冲的票拒绝作废。"""
    reason = ((body or {}).get("reason") or "").strip()
    with get_conn() as conn:
        try:
            res = invoice_doc.void_invoice(conn, invoice_id, reason)
        except TaxError as e:
            raise _http(e) from e
        conn.commit()
    return res


@router.get("/api/invoices/{invoice_id}/verify")
def verify_invoice(invoice_id: int):
    with get_conn() as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
        red = conn.execute("SELECT id, invoice_no FROM invoices WHERE red_of=?", (invoice_id,)).fetchone()
    if not inv:
        raise HTTPException(404, "invoice_not_found")
    payload = "|".join(str(x) for x in (
        inv["invoice_no"], inv["order_id"], inv["net_minor"], inv["tax_minor"], inv["gross_minor"],
        inv["currency"], inv["jurisdiction"], inv["doc_type"]))
    return {"invoice_no": inv["invoice_no"], "status": inv["status"],
            "doc_type": inv["doc_type"], "digest": hashlib.sha256(payload.encode()).hexdigest(),
            "red_flush_no": inv["red_flush_no"],
            "red_invoice": {"id": red["id"], "invoice_no": red["invoice_no"]} if red else None,
            "jurisdiction": inv["jurisdiction"], "currency": inv["currency"],
            "net_minor": inv["net_minor"], "tax_minor": inv["tax_minor"],
            "gross_minor": inv["gross_minor"], "verified_at_source": False,
            "note": "本机校验只证明库内记录未被改动；税务真伪需上电子税局/发票查验平台"}
