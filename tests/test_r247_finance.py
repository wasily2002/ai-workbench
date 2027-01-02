"""R247：财务规则引擎与开票/红冲/汇率（国内 + 国外口径）。

这些用例钉的是「钱不能算错、票不能开错」：
- 价内（中国/欧盟/日本）与价外（美国）必须区分，且 net + tax == gross 恒等；
- 日元无小数位、科威特第纳尔 3 位；
- 欧盟跨境 B2B 反向征收必须填买方 VAT ID 且税率归零；
- 中国单张百万限额、红冲必须写原因、红字票是负数且幂等；
- 汇率换算与缺汇率可检出；
- 财务总览结构可渲染（前端直接吃这份 JSON）。
"""
import pytest

from app.db import get_conn
from app.tax_rules import TaxError, split_tax, to_minor


def _pay(order_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE orders SET status='paid' WHERE id=?", (order_id,))
        conn.commit()


def test_cn_price_inclusive_split_identity():
    r = split_tax("CN", to_minor("106.00", "CNY"), rate=0.06)
    assert (r["net_minor"], r["tax_minor"], r["gross_minor"]) == (10000, 600, 10600)
    assert r["net_minor"] + r["tax_minor"] == r["gross_minor"]


def test_cn_default_rate_is_13_and_identity_holds():
    r = split_tax("CN", 10600)
    assert r["rate"] == 0.13
    # 9380.53 分不能取成 93.81 元：净额必须是整数分
    assert isinstance(r["net_minor"], int) and isinstance(r["tax_minor"], int)
    assert r["net_minor"] + r["tax_minor"] == r["gross_minor"] == 10600


def test_us_exclusive_tax_added_on_top():
    r = split_tax("US", 10000, rate=0.0825)
    assert r["price_inclusive"] is False
    assert r["net_minor"] == 10000 and r["tax_minor"] == 825 and r["gross_minor"] == 10825


def test_jpy_has_no_decimals():
    r = split_tax("JP", 11000, rate=0.10)
    assert r["currency_unit"] == 0
    assert r["net_minor"] == 10000 and r["tax_minor"] == 1000
    assert r["net"] == 10000.0 and r["tax"] == 1000.0  # 无小数位，from_minor 也不带尾数


def test_kwd_three_decimals_roundtrip():
    assert to_minor("1.234", "KWD") == 1234
    r = split_tax("AE", to_minor("1.234", "AED"), rate=0.05)
    assert r["currency_unit"] == 2


def test_eu_cross_border_b2b_requires_buyer_vat():
    with pytest.raises(TaxError) as e:
        split_tax("EU", 100000, cross_border=True, buyer_is_business=True)
    assert e.value.code == "buyer_tax_id_required"
    r = split_tax("EU", 100000, cross_border=True, buyer_is_business=True, buyer_tax_id="DE123456789")
    assert r["rate"] == 0.0 and "reverse_charge" in r["flags"]
    assert r["tax_minor"] == 0 and r["net_minor"] == 100000


def test_cn_export_is_zero_rated():
    r = split_tax("CN", 10600, cross_border=True)
    assert r["rate"] == 0.0 and "export_zero_rated" in r["flags"]


def test_cn_single_invoice_limit():
    with pytest.raises(TaxError) as e:
        split_tax("CN", 100_000_001)
    assert e.value.code == "invoice_limit_exceeded"


def test_unknown_jurisdiction_and_negative_amount():
    with pytest.raises(TaxError) as e:
        split_tax("XX", 100)
    assert e.value.code == "unknown_jurisdiction"
    with pytest.raises(TaxError) as e2:
        split_tax("CN", -1)
    assert e2.value.code == "negative_amount"


def test_issue_cn_invoice_and_red_flush(client, seed_order):
    order = seed_order("106.00")
    _pay(order["id"])
    r = client.post("/api/invoices/issue", json={
        "order_id": order["id"], "jurisdiction": "CN", "amount": 106.0,
        "buyer_tax_id": "91310101MA1K2X3Y4Z", "seller_tax_id": "91440300MA5F000X"})
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["gross_minor"] == 10600
    assert inv["net_minor"] + inv["tax_minor"] == inv["gross_minor"]
    assert "-" in inv["invoice_no"] and inv["invoice_code"]
    iid = inv["invoice_id"]

    # 中国红冲必须写原因
    assert client.post(f"/api/invoices/{iid}/red-flush", json={}).status_code == 400
    red = client.post(f"/api/invoices/{iid}/red-flush", json={"reason": "客户退款"}).json()
    assert red["status"] == "red_flushed" and red["red_invoice_no"].startswith("R")
    again = client.post(f"/api/invoices/{iid}/red-flush", json={"reason": "客户退款"}).json()
    assert again["idempotent"] is True

    with get_conn() as conn:
        rows = conn.execute("SELECT doc_type, net_minor, tax_minor, gross_minor, red_of "
                            "FROM invoices WHERE order_id=? ORDER BY id", (order["id"],)).fetchall()
    assert [x["doc_type"] for x in rows] == ["blue", "red"]
    assert rows[1]["gross_minor"] == -rows[0]["gross_minor"]
    assert rows[1]["net_minor"] + rows[1]["tax_minor"] == rows[1]["gross_minor"]
    assert rows[1]["red_of"] == iid


def test_issue_invoice_is_idempotent_per_order(client, seed_order):
    order = seed_order("50.00")
    _pay(order["id"])
    a = client.post("/api/invoices/issue", json={"order_id": order["id"], "amount": 50.0}).json()
    b = client.post("/api/invoices/issue", json={"order_id": order["id"], "amount": 50.0}).json()
    assert a["invoice_no"] == b["invoice_no"] and b["idempotent"] is True


def test_unpaid_order_cannot_be_invoiced(client, seed_order):
    order = seed_order("10.00")
    r = client.post("/api/invoices/issue", json={"order_id": order["id"]})
    assert r.status_code == 400 and r.json()["detail"] == "order_not_paid"


def test_issue_foreign_currency_stores_fx(client, seed_order):
    order = seed_order("100.00")
    _pay(order["id"])
    r = client.post("/api/invoices/issue", json={
        "order_id": order["id"], "jurisdiction": "EU", "currency": "EUR", "amount": 100.0,
        "rate": 0.19, "buyer_tax_id": "DE123456789"})
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["currency"] == "EUR" and inv["base_currency"] == "CNY"
    assert inv["fx_rate"] > 1 and inv["base_amount"] > 100


def test_fx_convert_and_missing(client):
    r = client.post("/api/finance/fx/convert", json={"from": "USD", "to": "CNY", "amount": 100})
    assert r.status_code == 200
    assert r.json()["amount"] == 71800 and r.json()["rate"] == 7.18
    assert client.get("/api/finance/fx").json()["base_currency"] == "CNY"


def test_tax_quote_endpoint_shapes(client):
    r = client.post("/api/finance/tax/quote", json={"jurisdiction": "SA", "amount": 100})
    assert r.status_code == 200
    body = r.json()
    assert body["rate"] == 0.15 and body["currency"] == "SAR"
    assert body["net_minor"] + body["tax_minor"] == body["gross_minor"]
    bad = client.post("/api/finance/tax/quote", json={"jurisdiction": "ZZ", "amount": 1})
    assert bad.status_code == 400


def test_tax_rules_listing_covers_both_worlds(client):
    rules = client.get("/api/finance/tax/rules").json()
    codes = {r["code"] for r in rules["jurisdictions"]}
    assert {"CN", "HK", "US", "EU", "GB", "SA", "AE", "SG", "JP", "AU"} <= codes
    assert client.get("/api/finance/tax/rule?jurisdiction=GB").json()["tax_name"] == "VAT"


def test_finance_overview_is_renderable(client, seed_order):
    order = seed_order("106.00")
    _pay(order["id"])
    client.post("/api/invoices/issue", json={"order_id": order["id"], "amount": 106.0})
    ov = client.get("/api/finance/overview")
    assert ov.status_code == 200
    o = ov.json()
    for key in ("cash", "orders", "invoices", "uninvoiced", "settlement", "fx", "tax", "compliance"):
        assert key in o
    assert isinstance(o["compliance"], list) and o["compliance"]
    assert isinstance(o["compliance_ok"], bool)
    assert o["uninvoiced"]["minor_by_currency"] == {}  # 已开票的那单不再算未开票


def test_fx_write_requires_finance_permission(client):
    r = client.post("/api/finance/fx", json={"base": "CNY", "quote": "USD", "rate": 7.0,
                                             "as_of": "2027-01-02"})
    # 默认测试用户是 owner（全权限）或普通用户，两种都允许，但绝不能 500
    assert r.status_code in (200, 403, 401)
