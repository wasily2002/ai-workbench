"""R247：财务中心接口（总览 / 税率规则 / 试算 / 汇率）。

权限口径：读归登录用户（财务数据脱敏到汇总层，不返单笔买受人信息之外的敏感字段），
写（改汇率）走 `finance:settle` 并需 step-up —— 汇率改错一个数字，等于把当月税基改错。
"""
from fastapi import APIRouter, Depends, HTTPException

from app import finance_center, fx, fx_source, stepup
from app.rbac import require_dep
from app.tax_rules import TaxError, all_rules, CURRENCIES, resolve, split_tax, from_minor, to_minor

router = APIRouter()


@router.get("/api/finance/overview")
def overview():
    return finance_center.overview()


@router.get("/api/finance/tax/rules")
def tax_rules():
    return {"currencies": [{"code": c, "unit": u, "name": n} for c, (u, n) in CURRENCIES.items()],
            "jurisdictions": all_rules()}


@router.get("/api/finance/tax/rule")
def tax_rule(jurisdiction: str = "CN"):
    try:
        return resolve(jurisdiction)
    except TaxError as e:
        raise HTTPException(400, e.code) from e


@router.post("/api/finance/tax/quote")
def tax_quote(body: dict):
    """试算：给辖区与金额，返回净额/税额/合计 + 合规提示。不落库。"""
    jurisdiction = str(body.get("jurisdiction") or "CN").upper()
    currency = (body.get("currency") or "").upper() or None
    amount = body.get("amount")
    if amount is None:
        raise HTTPException(400, "amount_required")
    try:
        rule = resolve(jurisdiction)
    except TaxError as e:
        raise HTTPException(400, e.code) from e
    cur = currency or rule["currency"]
    try:
        minor = to_minor(amount, cur)
        out = split_tax(jurisdiction, minor, currency=cur, rate=body.get("rate"),
                        inclusive=body.get("inclusive"),
                        cross_border=bool(body.get("cross_border")),
                        buyer_is_business=bool(body.get("buyer_is_business")),
                        buyer_tax_id=str(body.get("buyer_tax_id") or ""),
                        seller_tax_id=str(body.get("seller_tax_id") or ""))
    except TaxError as e:
        raise HTTPException(400, e.code) from e
    out["amount_given_minor"] = minor
    return out


@router.get("/api/finance/fx")
def fx_list(limit: int = 100):
    return {"base_currency": fx.base_currency(), "rates": fx.list_rates(limit)}


@router.get("/api/finance/fx/live")
def fx_live():
    """真实汇率源状态。顺手做「过期就在后台拉一次」，所以首屏不会被外网卡住。"""
    kicked = fx_source.refresh_in_background_if_stale()
    return {**fx_source.status(), "background_refresh": kicked}


@router.post("/api/finance/fx/refresh")
def fx_refresh(user_id: int = Depends(require_dep("finance:settle"))):
    """强制拉一次真实汇率并落库。手工改过的行不会被覆盖（见 fx_source.apply）。"""
    res = fx_source.refresh(force=True)
    if not res.get("ok"):
        raise HTTPException(502, "fx_source_unreachable: " + str(res.get("error") or ""))
    return {"operator": user_id, **res}


@router.post("/api/finance/fx")
def fx_set(body: dict, user_id: int = Depends(require_dep("finance:settle"))):
    stepup.check_step_up(user_id, body)
    try:
        res = fx.set_rate(body.get("base"), body.get("quote"), body.get("rate"),
                          body.get("as_of") or "", body.get("source") or "manual")
    except TaxError as e:
        raise HTTPException(400, e.code) from e
    return {"operator": user_id, **res}


@router.post("/api/finance/fx/convert")
def fx_convert(body: dict):
    try:
        src = (body.get("from") or fx.base_currency()).upper()
        dst = (body.get("to") or fx.base_currency()).upper()
        unit = CURRENCIES.get(src, (2, ""))[0]
        minor = to_minor(body.get("amount"), src) if body.get("amount") is not None \
            else int(body.get("amount_minor") or 0)
        out = fx.convert(minor, src, dst, body.get("as_of") or "")
    except TaxError as e:
        raise HTTPException(400, e.code) from e
    return {**out, "amount_human": from_minor(out["amount"], dst), "source_unit": unit}
