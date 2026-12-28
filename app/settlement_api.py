"""分账对账处置台 API（R203）。

权限：读与录入用 `finance:settle`；处置用 `finance:settle`，
但 `repost`（会把该批次的分账打回 pending 重推）额外过一次 step-up，
因为它会改写已经提交过的分账记录——这是唯一"动钱"的分支。
"""
from fastapi import APIRouter, Body, Depends, HTTPException

from app import settlement, stepup
from app.rbac import require_dep

router = APIRouter()


def _as_http(exc):
    msg = str(exc)
    code = {"recon_not_found": 404, "batch_not_found": 404}.get(msg, 409)
    return HTTPException(code, msg)


@router.get("/api/finance/settlement/stats")
def stats(user_id: int = Depends(require_dep("finance:settle"))):
    return settlement.stats()


@router.get("/api/finance/settlement/recons")
def recons(status: str = "", limit: int = 100,
           user_id: int = Depends(require_dep("finance:settle"))):
    return {"items": settlement.list_recons(status=(status or None), limit=limit),
            "tolerance": settlement.TOLERANCE, "resolutions": list(settlement.RESOLUTIONS)}


@router.post("/api/finance/settlement/statement")
def statement(body: dict = Body(...), user_id: int = Depends(require_dep("finance:settle"))):
    """录入通道对账单（或真实通道回调走同一条口径）→ 立即对账。"""
    batch_id = (body.get("batch_id") or "").strip()
    if not batch_id:
        raise HTTPException(422, "batch_id_required")
    try:
        total = float(body.get("provider_total"))
    except (TypeError, ValueError):
        raise HTTPException(422, "provider_total_required")
    try:
        return settlement.reconcile_batch(
            batch_id, provider_total=total, source=body.get("source") or "manual",
            detail=body.get("detail") or {})
    except ValueError as e:
        raise _as_http(e) from e


@router.post("/api/finance/settlement/batches/{batch_id}/reconcile")
def re_reconcile(batch_id: str, body: dict = Body(default={}),
                 user_id: int = Depends(require_dep("finance:settle"))):
    """重对一次（不录新总额时按最近一次通道总额算）。"""
    try:
        return settlement.reconcile_batch(
            batch_id, provider_total=body.get("provider_total"), source="manual")
    except ValueError as e:
        raise _as_http(e) from e


@router.post("/api/finance/settlement/recons/{recon_id}/resolve")
def resolve(recon_id: int, body: dict = Body(...),
            user_id: int = Depends(require_dep("finance:settle"))):
    resolution = (body.get("resolution") or "").strip()
    if resolution == "repost":
        stepup.check_step_up(user_id, body)
    try:
        res = settlement.resolve_recon(
            recon_id, resolution, note=(body.get("note") or "").strip(), operator_id=user_id)
    except ValueError as e:
        raise _as_http(e) from e
    return {"operator": user_id, **res}
