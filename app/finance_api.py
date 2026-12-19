"""财务操作：退款 / 分账，按 docs/PERMISSIONS.md 用 Bearer token 做 RBAC。

敏感操作二次验证（2026-12-19）：钱款流出类操作在 RBAC 之后再过一道 step-up——
已开启 2FA 的操作者必须在 body 里补 `totp` 或 `backup_code`，否则 401/403；
未开启 2FA 的账号保持 MVP 行为（不阻断），避免与"2FA 选配"的定位冲突。
"""
from fastapi import APIRouter, Depends, HTTPException

from app import stepup
from app.rbac import require_dep
from app.refund import refund_payment
from app.settlement import submit_split_for_order

router = APIRouter()


def _as_http(exc):
    """业务层用 ValueError 表达"找不到/状态不对"，别让它冒成 500。"""
    msg = str(exc)
    code = 404 if "not_found" in msg else 409
    return HTTPException(code, msg)


@router.post("/api/finance/refund")
def refund(body: dict, user_id: int = Depends(require_dep("finance:refund"))):
    stepup.check_step_up(user_id, body)
    try:
        res = refund_payment(int(body["payment_id"]), body.get("reason", ""))
    except ValueError as e:
        raise _as_http(e) from e
    return {"operator": user_id, **res}


@router.post("/api/finance/settle")
def settle(body: dict, user_id: int = Depends(require_dep("finance:settle"))):
    stepup.check_step_up(user_id, body)
    try:
        res = submit_split_for_order(int(body["order_id"]))
    except ValueError as e:
        raise _as_http(e) from e
    return {"operator": user_id, **res}
