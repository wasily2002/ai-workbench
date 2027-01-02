"""R247：多币种与汇率（记账本位币口径）。

规则
----
1. **一张单据只用一种币种**：外币单据按开票日汇率折算成本位币入账，同时把汇率写进单据，
   事后不允许「按今天的汇率重算上月账」——那是对账永远对不上的根源。
2. **汇率取「不晚于业务日期」的最近一条**（as_of 降序取第一条），没有就报 `fx_missing`，
   绝不悄悄按 1:1 折算。
3. **折算后再取整到目标币种最小单位**，日元/韩元没有小数位，不能补两位零。
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.db import get_conn
from app.tax_rules import BASE_CURRENCY, currency_unit, quantize, TaxError
from decimal import Decimal

BASE = (__import__("os").getenv("WB_BASE_CURRENCY") or BASE_CURRENCY).upper()


def base_currency() -> str:
    return BASE


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def set_rate(base: str, quote: str, rate: float, as_of: str = "", source: str = "manual") -> dict:
    base, quote = (base or "").upper(), (quote or "").upper()
    if not base or not quote:
        raise TaxError("bad_currency_pair")
    if base == quote:
        raise TaxError("same_currency", "同币种不需要汇率")
    rate = float(rate)
    if rate <= 0:
        raise TaxError("bad_rate", "汇率必须为正数")
    as_of = (as_of or _today()).strip()
    if len(as_of) != 10:
        raise TaxError("bad_date", "日期格式应为 YYYY-MM-DD")
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO fx_rates(base, quote, rate, as_of, source, created_at)
               VALUES (?,?,?,?,?,datetime('now'))
               ON CONFLICT(base, quote, as_of) DO UPDATE SET rate=excluded.rate, source=excluded.source""",
            (base, quote, rate, as_of, source))
        conn.commit()
    return {"base": base, "quote": quote, "rate": rate, "as_of": as_of, "source": source}


def get_rate(base: str, quote: str, as_of: str = "") -> dict:
    base, quote = (base or "").upper(), (quote or "").upper()
    if base == quote:
        return {"base": base, "quote": quote, "rate": 1.0, "as_of": as_of or _today(), "source": "identity"}
    as_of = (as_of or _today()).strip()
    with get_conn() as conn:
        row = conn.execute(
            """SELECT * FROM fx_rates WHERE base=? AND quote=? AND as_of<=?
               ORDER BY as_of DESC, id DESC LIMIT 1""", (base, quote, as_of)).fetchone()
        if not row:  # 反向报价（USD/CNY 有了但 CNY/USD 没录）
            inv = conn.execute(
                """SELECT * FROM fx_rates WHERE base=? AND quote=? AND as_of<=?
                   ORDER BY as_of DESC, id DESC LIMIT 1""", (quote, base, as_of)).fetchone()
            if inv and float(inv["rate"]) > 0:
                return {"base": base, "quote": quote, "rate": round(1 / float(inv["rate"]), 8),
                        "as_of": inv["as_of"], "source": f"inverse:{inv['source']}"}
    if not row:
        raise TaxError("fx_missing", f"没有 {base}/{quote} 在 {as_of} 或之前的汇率")
    return {"base": base, "quote": quote, "rate": float(row["rate"]),
            "as_of": row["as_of"], "source": row["source"]}


def convert(amount_minor: int, src: str, dst: str, as_of: str = "") -> dict:
    """最小单位整数换算；结果按目标币种小数位取整。"""
    src, dst = (src or BASE).upper(), (dst or BASE).upper()
    if src == dst:
        return {"amount": int(amount_minor), "currency": dst, "rate": 1.0,
                "as_of": as_of or _today(), "source": "identity"}
    r = get_rate(src, dst, as_of)
    unit_src, unit_dst = currency_unit(src), currency_unit(dst)
    human = Decimal(int(amount_minor)) / (10 ** unit_src)
    out = quantize(human * Decimal(str(r["rate"])), unit_dst)
    return {"amount": int(out * (10 ** unit_dst)), "currency": dst, "rate": r["rate"],
            "as_of": r["as_of"], "source": r["source"]}


def list_rates(limit: int = 100) -> list[dict]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM fx_rates ORDER BY as_of DESC, id DESC LIMIT ?", (limit,)).fetchall()]


def missing_for(currencies: list[str], as_of: str = "") -> list[str]:
    """哪些币种还没录到本位币的汇率（报表出现盲区时先看这个）。"""
    out = []
    for c in currencies:
        c = (c or "").upper()
        if not c or c == BASE:
            continue
        try:
            get_rate(c, BASE, as_of)
        except TaxError:
            out.append(c)
    return out
