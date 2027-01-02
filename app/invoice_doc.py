# Proprietary module - see LICENSE-PROPRIETARY.md (NOT Apache-2.0).
"""开票与红冲的内核（无 HTTP，供接口层与退款流程共用）。

为什么内核要和路由分开：退款流程（`app/refund.py`）也要红冲，但它自己开事务。
如果红冲只写在 `/api/invoices/{id}/red-flush` 里，退款那条路就会退化成
「把原票状态改成 red_flushed」——票面上没有红字票、金额还是正数，账和票两边对不上。
所以这里全部函数都收 `conn`，由调用方负责事务边界。

发票号规则
----------
- 中国：发票代码 8 位 + 发票号码 8 位（本机按 4+4 与 8 位生成，真实税局是 12 位代码 / 数电票 20 位）；
- 国际：`INV-<年>-<6 位连续序>`，红字票加 `R-` 前缀；
- 两者都从 `invoice_seq` 自增，撞号等于废票，不能用随机串。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from app import fx
from app.config import settings
from app.db import DB_PATH
from app.tax_rules import TaxError, currency_unit, invoice_no_rule, resolve, split_tax, to_minor, from_minor

INVOICE_DIR = os.path.abspath(os.path.join(os.path.dirname(DB_PATH), "..", "exports", "invoices"))


def next_seq(conn, scope: str) -> int:
    conn.execute("INSERT OR IGNORE INTO invoice_seq(scope, last_value) VALUES (?, 0)", (scope,))
    conn.execute("UPDATE invoice_seq SET last_value=last_value+1, updated_at=datetime('now') WHERE scope=?",
                 (scope,))
    return int(conn.execute("SELECT last_value FROM invoice_seq WHERE scope=?", (scope,)).fetchone()[0])


def assign_no(conn, jurisdiction: str, doc_type: str = "blue") -> tuple[str, str]:
    rule = invoice_no_rule(jurisdiction)
    if rule["scheme"] == "cn_tax_invoice":
        code_seq = next_seq(conn, "cn_code")
        num = next_seq(conn, "cn_number")
        invoice_code = f"{code_seq % 10000:04d}{num % 10000:04d}"
        no = f"{invoice_code}-{num:08d}"
        return (f"R{no}" if doc_type == "red" else no), invoice_code
    seq = next_seq(conn, "seq_INV")
    year = datetime.now(timezone.utc).strftime("%Y")
    return f"{'R-' if doc_type == 'red' else ''}INV-{year}-{seq:06d}", ""


def write_doc(invoice_no: str, lines: list[str]) -> str:
    os.makedirs(INVOICE_DIR, exist_ok=True)
    path = os.path.join(INVOICE_DIR, f"{invoice_no.replace('/', '_')}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def issue(conn, order_id: int, *, jurisdiction: str = "CN", currency: str | None = None,
          amount=None, rate=None, inclusive=None, cross_border=False, buyer_is_business=False,
          buyer_tax_id: str = "", seller_tax_id: str = "", buyer_name: str = "",
          doc_type: str = "electronic") -> dict:
    """开一张蓝票。金额口径：给了 amount 就按它（原币），否则用订单金额。"""
    order = conn.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    if not order:
        raise TaxError("order_not_found")
    if order["status"] != "paid":
        raise TaxError("order_not_paid")

    jurisdiction = (jurisdiction or "CN").upper()
    rule = resolve(jurisdiction)
    currency = (currency or order["currency"] or rule["currency"]).upper()

    if amount is not None:
        amount_minor = to_minor(amount, currency)
    else:
        src = (order["currency"] or "CNY").upper()
        amount_minor = to_minor(order["amount"], src)
        if src != currency:
            amount_minor = fx.convert(amount_minor, src, currency)["amount"]

    split = split_tax(jurisdiction, amount_minor, currency=currency, rate=rate,
                      inclusive=inclusive, cross_border=cross_border,
                      buyer_is_business=buyer_is_business,
                      buyer_tax_id=buyer_tax_id, seller_tax_id=seller_tax_id)

    base = fx.base_currency()
    if currency == base:
        fx_info = {"rate": 1.0, "as_of": None, "base_amount": split["gross_minor"]}
    else:
        conv = fx.convert(split["gross_minor"], currency, base)
        fx_info = {"rate": conv["rate"], "as_of": conv["as_of"], "base_amount": conv["amount"]}

    invoice_no, invoice_code = assign_no(conn, jurisdiction, "blue")
    compliance = {
        "einvoice": rule["einvoice"],
        "invoice_fields": rule["invoice_fields"],
        "flags": split["flags"],
        "hints": split["hints"],
        "provider": settings.INVOICE_PROVIDER,
        "fx": fx_info,
    }
    unit = currency_unit(currency)
    pdf_path = write_doc(invoice_no, [
        f"电子发票（{settings.INVOICE_PROVIDER}）· {rule['name']} · {rule['tax_name']}",
        f"发票号：{invoice_no}（代码 {invoice_code or '—'}）",
        f"订单：{order['out_trade_no']}    币种：{currency}",
        f"购买方：{buyer_name or order['buyer']}    买方税号：{buyer_tax_id or '—'}",
        f"不含税金额：{split['net']:.{unit}f}",
        f"税率：{split['rate'] * 100:.2f}%    税额：{split['tax']:.{unit}f}",
        f"价税合计：{split['gross']:.{unit}f}",
        *(["备注：Reverse charge（反向征收，由买方申报）"]
          if "reverse_charge" in split["flags"] else []),
    ])
    cur = conn.execute(
        """INSERT INTO invoices(order_id, invoice_no, invoice_code, type, amount, tax, pdf_url, status,
                                jurisdiction, currency, tax_rate, net_minor, tax_minor, gross_minor,
                                seller_tax_id, buyer_name, buyer_tax_id, doc_type, reverse_charge,
                                fx_rate, fx_as_of, base_currency, base_amount_minor, compliance_json)
           VALUES (?,?,?,?,?,?,?,'issued',?,?,?,?,?,?,?,?,?, 'blue',?,?,?,?,?,?)""",
        (order_id, invoice_no, invoice_code, doc_type, split["gross"], split["tax"], pdf_path,
         jurisdiction, currency, split["rate"], split["net_minor"], split["tax_minor"],
         split["gross_minor"], seller_tax_id, buyer_name or order["buyer"], buyer_tax_id,
         1 if "reverse_charge" in split["flags"] else 0,
         fx_info["rate"], fx_info["as_of"], base, fx_info["base_amount"],
         json.dumps(compliance, ensure_ascii=False)))
    return {"invoice_id": cur.lastrowid, "invoice_no": invoice_no, "invoice_code": invoice_code,
            "jurisdiction": jurisdiction, "currency": currency, "rate": split["rate"],
            "net": split["net"], "tax": split["tax"], "gross": split["gross"],
            "amount": split["gross"], "net_minor": split["net_minor"],
            "tax_minor": split["tax_minor"], "gross_minor": split["gross_minor"],
            "base_currency": base, "base_amount": from_minor(fx_info["base_amount"], base),
            "fx_rate": fx_info["rate"], "fx_as_of": fx_info["as_of"],
            "flags": split["flags"], "hints": split["hints"],
            "compliance": compliance, "pdf_url": pdf_path}


def void_invoice(conn, invoice_id: int, reason: str = "") -> dict:
    """作废（void）：当月开具、未交付/未认证的票收回全部联次时用。

    与红冲的区别是账务处理：作废是「这张票不算数」，不开负数票、不进红字台账；
    红冲是已经交付或对方已认证，必须开一张负数红字票把它冲掉。
    共同点：票号一律**不复用**，票面留档 —— 复用号码是税务口径里最硬的一条红线。
    """
    inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not inv:
        raise TaxError("invoice_not_found")
    doc_type = (inv["doc_type"] or "blue")
    if doc_type == "red":
        raise TaxError("red_doc_cannot_void", "红字票不能作废：作废它等于把原票的冲销抽掉，应作废原蓝票再重开")
    if inv["status"] == "void":
        return {"invoice_id": invoice_id, "status": "void", "idempotent": True,
                "void_reason": inv["void_reason"]}
    if inv["status"] == "red_flushed":
        raise TaxError("already_red_flushed",
                       "这张票已开红字票冲销，不能再作废：两套口径同时用会让账与票对不上")
    reason = (reason or "").strip()
    if len(reason) < 2:
        raise TaxError("void_requires_reason", "作废必须写明原因（例如：开错票、客户退单、测试票）")
    conn.execute("UPDATE invoices SET status='void', void_reason=?, voided_at=datetime('now') "
                 "WHERE id=?", (reason, invoice_id))
    return {"invoice_id": invoice_id, "invoice_no": inv["invoice_no"], "status": "void",
            "void_reason": reason, "note": "票号不复用；票面留档，报表与合规统计不再计入"}


def red_flush(conn, invoice_id: int, reason: str = "manual") -> dict:
    """红冲：开负数红字发票指向原票，原票转 red_flushed。中国口径要求理由。"""
    inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
    if not inv:
        raise TaxError("invoice_not_found")
    if (inv["doc_type"] or "blue") == "red":
        raise TaxError("already_red_doc")
    if inv["status"] == "red_flushed":
        red = conn.execute("SELECT id, invoice_no FROM invoices WHERE red_of=?", (invoice_id,)).fetchone()
        return {"invoice_id": invoice_id, "status": "red_flushed",
                "red_invoice_id": red["id"] if red else None,
                "red_invoice_no": red["invoice_no"] if red else None, "idempotent": True}
    reason = (reason or "").strip()
    if (inv["jurisdiction"] or "CN") == "CN":
        if len(reason) < 2:
            raise TaxError("cn_red_flush_requires_reason", "中国红冲必须写明原因（红字确认单摘要）")
    elif not reason:
        reason = "manual"

    no, code = assign_no(conn, inv["jurisdiction"] or "CN", "red")
    try:
        compliance = json.loads(inv["compliance_json"] or "{}")
    except Exception:
        compliance = {}
    compliance["red_flush"] = {"reason": reason, "original": inv["invoice_no"],
                               "note": "中国红冲需红字确认单；欧盟/英国红字票需注明原票号与原因"}
    currency = inv["currency"] or "CNY"
    # 兼容 R247 之前开的历史票：老行没有 net_minor/gross_minor/fx 列，金额只有 amount(含税)/tax。
    gift = inv["gross_minor"]
    if gift is None:
        gift = to_minor(inv["amount"] or 0, currency)
    net_minor = inv["net_minor"] if inv["net_minor"] is not None else gift - to_minor(inv["tax"] or 0, currency)
    tax_minor = inv["tax_minor"] if inv["tax_minor"] is not None else gift - net_minor
    pdf_path = write_doc(no, [
        f"红字发票（{settings.INVOICE_PROVIDER}）",
        f"发票号：{no}", f"冲销原票：{inv['invoice_no']}", f"原因：{reason}",
        f"价税合计：-{from_minor(gift, currency):.2f}",
    ])
    base_minor = inv["base_amount_minor"]
    if base_minor is None:
        base_minor = fx.convert(gift, currency, fx.base_currency())["amount"]
    cur = conn.execute(
        """INSERT INTO invoices(order_id, invoice_no, invoice_code, type, amount, tax, pdf_url,
                                status, jurisdiction, currency, tax_rate, net_minor, tax_minor,
                                gross_minor, seller_tax_id, buyer_name, buyer_tax_id, doc_type,
                                reverse_charge, fx_rate, fx_as_of, base_currency, base_amount_minor,
                                compliance_json, red_of)
           VALUES (?,?,?,?,?,?,?,'issued',?,?,?,?,?,?,?,?,?, 'red',?,?,?,?,?,?,?)""",
        (inv["order_id"], no, code, "red", -from_minor(gift, currency),
         -from_minor(tax_minor, currency), pdf_path,
         inv["jurisdiction"] or "CN", currency, inv["tax_rate"] or 0.0,
         -net_minor, -tax_minor, -gift,
         inv["seller_tax_id"], inv["buyer_name"], inv["buyer_tax_id"], inv["reverse_charge"] or 0,
         inv["fx_rate"] or 1.0, inv["fx_as_of"],
         inv["base_currency"] or fx.base_currency(), -base_minor,
         json.dumps(compliance, ensure_ascii=False), invoice_id))
    red_id = cur.lastrowid
    conn.execute("""UPDATE invoices SET status='red_flushed', red_flush_no=?, red_flushed_at=datetime('now'),
                    red_flush_reason=? WHERE id=?""", (no, reason, invoice_id))
    return {"invoice_id": invoice_id, "status": "red_flushed", "red_flush_no": no,
            "red_invoice_id": red_id, "red_invoice_no": no, "reason": reason}
