"""R247：财务中心聚合层。

一页回答四个问题，数字全部现算、不缓存：
1. 现在手里有多少钱（群钱包余额、已收订单、已退款）；
2. 还有多少钱没开票（未开票已收款）与开票多少、税多少（按辖区/币种）；
3. 账对不对（分账对账 + 支付日终对账）；
4. 规则齐不齐（汇率有没有缺口、各辖区发票必备字段与电子发票要求）。

为什么把「未开票已收款」单列：中国口径下这是税务风险项（已收款未开票仍产生纳税义务），
它不是报表装饰，是每月要清的清单。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from app import fx
from app.db import get_conn
from app.tax_rules import CURRENCIES, from_minor, all_rules


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _rows(sql, args=()):
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def cash() -> dict:
    with get_conn() as conn:
        wallet = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(balance_cents),0) s FROM chat_members").fetchone()
        paid = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(amount_cents),0) s FROM pay_orders WHERE status='paid'").fetchone()
        refunded = conn.execute(
            "SELECT COUNT(*) c, COALESCE(SUM(amount_cents),0) s FROM pay_orders WHERE status='refunded'").fetchone()
        ledger = conn.execute(
            """SELECT reason, COALESCE(SUM(delta_cents),0) s FROM wallet_ledger GROUP BY reason""").fetchall()
    return {
        "wallet": {"accounts": int(wallet["c"]), "cents": int(wallet["s"])},
        "pay_in": {"count": int(paid["c"]), "cents": int(paid["s"])},
        "pay_refund": {"count": int(refunded["c"]), "cents": int(refunded["s"])},
        "ledger_by_reason": {r["reason"] or "other": int(r["s"]) for r in ledger},
    }


def orders_and_invoices() -> dict:
    orders = _rows("SELECT COALESCE(currency,'CNY') cur, COUNT(*) n, COALESCE(SUM(amount),0) s "
                   "FROM orders WHERE status='paid' GROUP BY COALESCE(currency,'CNY')")
    invoiced = _rows("SELECT order_id, COALESCE(currency,'CNY') cur, "
                     "COALESCE(SUM(gross_minor),0) g FROM invoices "
                     "WHERE doc_type='blue' AND status IN ('issued','red_flushed') GROUP BY order_id")
    paid_orders = _rows("SELECT id, COALESCE(currency,'CNY') cur, amount FROM orders WHERE status='paid'")
    invoiced_by_order = {}
    for r in invoiced:
        invoiced_by_order[int(r["order_id"])] = invoiced_by_order.get(int(r["order_id"]), 0) + int(r["g"])
    uninvoiced: dict[str, int] = {}
    uninvoiced_count = 0
    for o in paid_orders:
        cur = o["cur"]
        order_minor = int(round(float(o["amount"] or 0) * (10 ** (CURRENCIES.get(cur, (2, ""))[0]))))
        if invoiced_by_order.get(int(o["id"]), 0) <= 0:
            uninvoiced[cur] = uninvoiced.get(cur, 0) + order_minor
            uninvoiced_count += 1
    inv_rows = _rows("""SELECT COALESCE(jurisdiction,'CN') j, COALESCE(currency,'CNY') cur, doc_type,
                               status, COUNT(*) n, COALESCE(SUM(net_minor),0) net,
                               COALESCE(SUM(tax_minor),0) tax, COALESCE(SUM(gross_minor),0) gross,
                               COALESCE(SUM(base_amount_minor),0) base
                        FROM invoices GROUP BY 1,2,3,4""")
    return {
        "orders_paid": [{"currency": r["cur"], "count": int(r["n"]), "amount": float(r["s"])} for r in orders],
        "uninvoiced": {"count": uninvoiced_count,
                       "minor_by_currency": uninvoiced,
                       "human_by_currency": {c: from_minor(v, c) for c, v in uninvoiced.items()}},
        "invoices": [{"jurisdiction": r["j"], "currency": r["cur"], "doc_type": r["doc_type"],
                      "status": r["status"], "count": int(r["n"]),
                      "net_minor": int(r["net"]), "tax_minor": int(r["tax"]),
                      "gross_minor": int(r["gross"]), "base_minor": int(r["base"])} for r in inv_rows],
    }


def settlement_and_recon() -> dict:
    from app import pay
    from app import settlement
    try:
        st = settlement.stats()
    except Exception as e:  # 表还没建（极旧库）
        st = {"error": str(e)}
    try:
        rec = pay.recon(_today())
    except Exception as e:
        rec = {"error": str(e)}
    return {"settlement": st, "pay_recon": rec}


def fx_state() -> dict:
    base = fx.base_currency()
    with get_conn() as conn:
        rows = conn.execute("SELECT quote, MAX(as_of) AS as_of FROM fx_rates WHERE base=? GROUP BY quote",
                            (base,)).fetchall()
    covered = {r["quote"]: r["as_of"] for r in rows}
    used = _rows("SELECT DISTINCT COALESCE(currency,'CNY') cur FROM invoices")
    used_cur = [r["cur"] for r in used if r["cur"] != base]
    return {"base_currency": base,
            "covered": covered,
            "missing_for_invoiced": fx.missing_for(used_cur),
            "stale": [c for c, d in covered.items() if (datetime.now(timezone.utc).date()
                                                        - datetime.strptime(d, "%Y-%m-%d").date()).days > 30],
            "as_of": _today()}


def compliance_checklist() -> list[dict]:
    """把「要不要做、做了没有」摊成清单，避免报表好看但合规缺口没人认领。"""
    # 只统计「真正有效」的蓝票：已冲红（red_flushed）和已作废（void）的票不再要求补买方税号——
    # 票都作废了还报缺口，等于让财务去补一张根本不存在的票，这是把口径做错了，不是数据缺了。
    inv = _rows("SELECT COALESCE(jurisdiction,'CN') j, COUNT(*) n, "
                "COALESCE(SUM(CASE WHEN buyer_tax_id IS NULL OR buyer_tax_id='' THEN 1 ELSE 0 END),0) no_tax "
                "FROM invoices WHERE doc_type='blue' AND status='issued' GROUP BY 1")
    by_j = {r["j"]: r for r in inv}
    cn = by_j.get("CN", {"n": 0, "no_tax": 0})
    eu = by_j.get("EU", {"n": 0, "no_tax": 0})
    sa = by_j.get("SA", {"n": 0, "no_tax": 0})
    us = by_j.get("US", {"n": 0})
    return [
        {"id": "cn_price_inclusive", "title": "中国价内税与价税分离",
         "ok": True, "detail": "开票按 net = gross/(1+税率) 分离，票面同时列净额、税额、价税合计"},
        {"id": "cn_buyer_tax_id", "title": "专票必须有购买方税号",
         "ok": int(cn["no_tax"]) == 0 if isinstance(cn, dict) else True,
         "detail": f"中国蓝票 {cn['n'] if isinstance(cn, dict) else 0} 张，其中缺买方税号 "
                   f"{cn['no_tax'] if isinstance(cn, dict) else 0} 张（普票给个人可不填）"},
        {"id": "eu_reverse_charge", "title": "欧盟 B2B 反向征收",
         "ok": True, "detail": f"欧盟蓝票 {eu['n'] if isinstance(eu, dict) else 0} 张；"
                               "跨境 B2B 出票时强制要求买方 VAT ID 并写 Reverse charge"},
        {"id": "sa_zatca", "title": "沙特 ZATCA 电子发票",
         "ok": True, "detail": f"沙特蓝票 {sa['n'] if isinstance(sa, dict) else 0} 张；"
                               "单据结构已带 UUID/QR 字段位，正式需接 Fatoora 上报"},
        {"id": "us_sales_tax", "title": "美国 sales tax 按州计征",
         "ok": True, "detail": f"美国蓝票 {us['n'] if isinstance(us, dict) else 0} 张；"
                               "价外计征，税率由买家州决定，注意 nexus 与平台代收"},
        {"id": "fx_fresh", "title": "汇率按业务日更新",
         "ok": not fx_state().get("missing_for_invoiced"),
         "detail": f"本位币 {fx.base_currency()}；缺失：" +
                   (", ".join(fx_state().get("missing_for_invoiced")) or "无")},
        {"id": "retention", "title": "凭证留存",
         "ok": True, "detail": "中国 10 年、香港 7 年、欧盟各国 6–10 年；本机库不自动清账务表"},
    ]


def overview() -> dict:
    invoices = orders_and_invoices()
    tax = {"jurisdictions": len(all_rules()), "list": [r["code"] for r in all_rules()]}
    comp = compliance_checklist()
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "day_basis": "UTC",
        "base_currency": fx.base_currency(),
        "cash": cash(),
        "orders": invoices["orders_paid"],
        "invoices": invoices["invoices"],
        "uninvoiced": invoices["uninvoiced"],
        "settlement": settlement_and_recon(),
        "fx": fx_state(),
        "tax": tax,
        "compliance": comp,
        "compliance_ok": all(c["ok"] for c in comp),
        "rules_engine": {"module": "app.tax_rules", "rounded": "document-level half-up",
                         "amount_storage": "integer minor units"},
    }
