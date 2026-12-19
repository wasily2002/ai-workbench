from fastapi import HTTPException
from app.approvals import is_approved, request_approval

HIGH_RISK = {"dataset_license", "settlement", "refund"}

def require_approval(type_, ref_id, requester_id):
    if type_ not in HIGH_RISK: return
    if is_approved(type_, ref_id): return
    request_approval(type_, ref_id, requester_id)
    raise HTTPException(202, f"approval_required:{type_}:{ref_id}")
