"""R64：支付的 HTTP 面。路由前缀 `/api/pay`。"""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from app import pay

router = APIRouter(prefix="/api/pay", tags=["pay"])

CODES = {"amount_required": 400, "amount_too_large": 400, "bad_day": 400,
         "group_not_found": 404, "member_not_found": 404, "order_not_found": 404,
         "order_not_paid": 409, "order_refunded": 409, "already_refunded": 409,
         "balance_low": 409, "bad_signature": 401, "mock_disabled": 403,
         # R204 未成年人门禁：一律 403，且 detail 就是 reason（前端按 reason 出中文）
         "minor_unverified": 403, "minor_under_8": 403, "guardian_consent_required": 403,
         "per_order_limit": 403, "monthly_limit": 403, "user_not_found": 404}


class TopupBody(BaseModel):
    group_id: int
    member_id: int
    cents: int
    provider: str = "mock"
    subject: str = ""


class RefundBody(BaseModel):
    reason: str = ""


@router.post("/topup")
def post_topup(b: TopupBody):
    """下充值单。返回单号 + 支付串；钱此时还没进任何人的钱包。"""
    try:
        return pay.create_topup(b.group_id, b.member_id, b.cents, b.provider, b.subject)
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)


@router.get("/orders/{no}")
def get_order(no: str):
    try:
        return pay.get_order(no)
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)


@router.post("/notify")
async def notify(request: Request, x_pay_signature: str = Header(None)):
    """第三方回调（也是沙箱的落点）。原文验签，不做 JSON 重排。"""
    body = (await request.body()).decode("utf-8", "replace")
    try:
        return pay.notify(body, x_pay_signature)
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)


@router.post("/mock/pay")
def mock_pay(body: dict):
    """沙箱收银台：模拟"我付了"。只在 provider=mock 时可用。"""
    no = (body or {}).get("order_no") or ""
    try:
        return pay.mock_pay(no)
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)


@router.post("/orders/{no}/refund")
def post_refund(no: str, b: RefundBody | None = None):
    try:
        return pay.refund(no, (b.reason if b else ""))
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)


@router.get("/ledger")
def get_ledger(group_id: int | None = None, member_id: int | None = None, limit: int = 50):
    return {"ledger": pay.ledger(group_id, member_id, limit), "sandbox": pay.is_sandbox()}


@router.get("/recon")
def get_recon(day: str = ""):
    try:
        return pay.recon(day)
    except pay.PayError as e:
        raise HTTPException(CODES.get(e.code, 400), e.code)
