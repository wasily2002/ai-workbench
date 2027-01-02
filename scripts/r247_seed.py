"""R247 取证用种子：造几张真实口径的票（中国蓝票/红字票、欧盟反向征收、日本日元），
让财务页的汇总与列表不是空表。只写本机开发库。"""
from app.db import get_conn, apply_migrations
from app import invoice_doc

apply_migrations(verbose=False)

SEEDS = [
    ({"order_type": "service", "ref_id": "r247-cn", "buyer": "深圳某客户", "seller": "wasily",
      "amount": 1060.0, "currency": "CNY"}, {"jurisdiction": "CN", "buyer_tax_id": "91440300MA5F000X1",
                                             "seller_tax_id": "91440300MA5F000X", "buyer_name": "深圳某客户"}),
    ({"order_type": "service", "ref_id": "r247-eu", "buyer": "Berlin GmbH", "seller": "wasily",
      "amount": 2400.0, "currency": "EUR"}, {"jurisdiction": "EU", "currency": "EUR", "rate": 0.19,
                                            "buyer_tax_id": "DE123456789", "buyer_name": "Berlin GmbH",
                                            "cross_border": True, "buyer_is_business": True}),
    ({"order_type": "service", "ref_id": "r247-jp", "buyer": "株式会社サンプル", "seller": "wasily",
      "amount": 33000.0, "currency": "JPY"}, {"jurisdiction": "JP", "currency": "JPY", "rate": 0.10,
                                            "buyer_name": "株式会社サンプル"}),
    ({"order_type": "service", "ref_id": "r247-sa", "buyer": "Riyadh Trading", "seller": "wasily",
      "amount": 1150.0, "currency": "SAR"}, {"jurisdiction": "SA", "currency": "SAR", "rate": 0.15,
                                          "buyer_tax_id": "300123456700003", "buyer_name": "Riyadh Trading"}),
    ({"order_type": "service", "ref_id": "r247-us", "buyer": "Austin LLC", "seller": "wasily",
      "amount": 500.0, "currency": "USD"}, {"jurisdiction": "US", "currency": "USD", "rate": 0.0825,
                                          "buyer_name": "Austin LLC"}),
]

with get_conn() as conn:
    made = []
    for order, opts in SEEDS:
        oid = conn.execute(
            "INSERT INTO orders(order_type, ref_id, buyer, seller, amount, currency, status, out_trade_no) "
            "VALUES (?,?,?,?,?,?,'paid',?)",
            (order["order_type"], order["ref_id"], order["buyer"], order["seller"], order["amount"],
             order["currency"], "OTN-R247-" + order["ref_id"])).lastrowid
        res = invoice_doc.issue(conn, oid, **opts)
        made.append((order["ref_id"], res["invoice_no"], res["net"], res["tax"], res["gross"],
                     res["currency"], res["flags"]))
    conn.commit()

print("seeded:")
for m in made:
    print(" ", m)
with get_conn() as conn:
    # 让「手里有多少」不是全 0：一笔已付充值 + 一笔已退 + 群钱包余额
    conn.execute("INSERT INTO chat_members(group_id, kind, name, balance_cents) "
                 "VALUES (1,'ai','取证钱包', 200000)")
    conn.execute("INSERT INTO pay_orders(order_no, group_id, member_id, amount_cents, currency, provider, "
                 "subject, status, out_trade_no, paid_at) "
                 "VALUES ('PO-R247-1',1,1,200000,'CNY','mock','群钱包充值','paid','OTNP-R247-1',datetime('now'))")
    conn.execute("INSERT INTO pay_orders(order_no, group_id, member_id, amount_cents, currency, provider, "
                 "subject, status, out_trade_no, paid_at, refunded_at) "
                 "VALUES ('PO-R247-2',1,1,30000,'CNY','mock','群钱包充值','refunded','OTNP-R247-2',datetime('now'),datetime('now'))")
    conn.execute("INSERT INTO wallet_ledger(group_id, member_id, delta_cents, balance_after, reason, ref) "
                 "VALUES (1,1,200000,200000,'topup','OTNP-R247-1')")
    conn.execute("INSERT INTO wallet_ledger(group_id, member_id, delta_cents, balance_after, reason, ref) "
                 "VALUES (1,1,30000,230000,'topup','OTNP-R247-2')")
    conn.execute("INSERT INTO wallet_ledger(group_id, member_id, delta_cents, balance_after, reason, ref) "
                 "VALUES (1,1,-30000,200000,'pay_refund','OTNP-R247-2')")
    conn.commit()

with get_conn() as conn:
    blue = conn.execute("SELECT id, invoice_no FROM invoices WHERE jurisdiction='CN' AND doc_type='blue' "
                        "AND status='issued' ORDER BY id DESC LIMIT 1").fetchone()
    if blue:
        print(" red flush ->", invoice_doc.red_flush(conn, blue["id"], "客户退款，金额录错"))
        conn.commit()
    rows = conn.execute("SELECT jurisdiction, doc_type, COUNT(*), SUM(gross_minor) FROM invoices "
                        "GROUP BY 1,2").fetchall()
print("by jurisdiction:", [tuple(r) for r in rows])
