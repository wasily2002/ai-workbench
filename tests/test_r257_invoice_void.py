# -*- coding: utf-8 -*-
"""R257：发票「作废」与合规口径修正。

两个真实问题：
1. 合规清单把**已冲红**和**已作废**的蓝票也算成「必须补买方税号」——票都作废了还报缺口；
2. 工作台只有红冲，没有「作废」。中国口径里作废（当月开错、票还没交出去、票号不复用）与红冲（已交付/已认证，
   必须开负数红字票）是两件事，混着用会让账与票对不上。
"""
import os

import pytest

from app import finance_center, invoice_doc
from app.db import get_conn
from app.tax_rules import TaxError


def _blue(conn, **kw):
    cols = {"order_id": 1, "invoice_no": kw.pop("invoice_no", "T1"), "status": "issued",
            "jurisdiction": "CN", "doc_type": "blue", "currency": "CNY",
            "buyer_name": kw.pop("buyer_name", "客户"), "buyer_tax_id": kw.pop("buyer_tax_id", "")}
    cols.update(kw)
    ks = ",".join(cols)
    qs = ",".join("?" * len(cols))
    cur = conn.execute(f"INSERT INTO invoices({ks}) VALUES({qs})", tuple(cols.values()))
    conn.commit()
    return cur.lastrowid


def test_void_marks_status_and_keeps_number(client):
    with get_conn() as conn:
        iid = _blue(conn, invoice_no="VOID-1")
        res = invoice_doc.void_invoice(conn, iid, "开错票")
        conn.commit()
        row = conn.execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone()
    assert res["status"] == "void"
    assert row["status"] == "void"
    assert row["void_reason"] == "开错票"
    assert row["voided_at"]
    assert row["invoice_no"] == "VOID-1", "票号必须保留，不允许复用"


def test_void_requires_reason(client):
    with get_conn() as conn:
        iid = _blue(conn, invoice_no="VOID-2")
        with pytest.raises(TaxError):
            invoice_doc.void_invoice(conn, iid, "")


def test_void_rejects_red_flushed_and_red_doc(client):
    with get_conn() as conn:
        a = _blue(conn, invoice_no="VOID-3", status="red_flushed")
        b = _blue(conn, invoice_no="RED-3", doc_type="red")
        with pytest.raises(TaxError):
            invoice_doc.void_invoice(conn, a, "已红冲")
        with pytest.raises(TaxError):
            invoice_doc.void_invoice(conn, b, "红字票")


def test_compliance_ignores_void_and_red_flushed(client):
    def cn_row():
        return [c for c in finance_center.compliance_checklist() if c["id"] == "cn_buyer_tax_id"][0]

    before = cn_row()["detail"]
    with get_conn() as conn:
        _blue(conn, invoice_no="V-9", status="void")            # 作废：不该报缺口
        _blue(conn, invoice_no="RF-9", status="red_flushed")    # 已冲红：不该报缺口
        conn.commit()
    after = cn_row()["detail"]
    assert before == after, f"作废/已冲红的票被算进缺口了：{before} → {after}"
    # 口径必须只认 issued：直接和库里的有效张数对一遍，别让「恰好相等」骗过去
    with get_conn() as conn:
        missing = conn.execute(
            "SELECT COUNT(*) FROM invoices WHERE doc_type='blue' AND status='issued' "
            "AND (buyer_tax_id IS NULL OR buyer_tax_id='')").fetchone()[0]
    assert f"缺买方税号 {missing} 张" in after, after


def test_api_void_endpoint(client):
    with get_conn() as conn:
        iid = _blue(conn, invoice_no="API-1")
        conn.commit()
    r = client.post(f"/api/invoices/{iid}/void", json={"reason": "客户退单"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "void"
    # 再作一次是幂等，不报错
    r2 = client.post(f"/api/invoices/{iid}/void", json={"reason": "客户退单"})
    assert r2.status_code == 200 and r2.json().get("idempotent") is True


def test_frontend_has_void_entry():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "hud", "finance.html"), encoding="utf-8").read()
    assert "openVoid" in src and "data-void" in src and "/void" in src
    assert "票号不复用" in src, "作废弹窗没讲清票号不复用"
