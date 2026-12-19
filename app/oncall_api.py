"""值班表接口。"""
from fastapi import APIRouter, Depends, HTTPException

from app import oncall
from app.auth import current_user
from app.rbac import require_dep

router = APIRouter()


@router.get("/api/admin/oncall")
def list_oncall(level: int = None, limit: int = 100, user_id: int = Depends(current_user)):
    return {"items": oncall.list_shifts(level, limit), "current": oncall.snapshot()}


@router.post("/api/admin/oncall")
def create_oncall(body: dict, user_id: int = Depends(require_dep("admin:ops"))):
    try:
        return oncall.add(body.get("level"), body.get("user_id"),
                          body.get("start_at"), body.get("end_at"), body.get("note", ""))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.delete("/api/admin/oncall/{shift_id}")
def delete_oncall(shift_id: int, user_id: int = Depends(require_dep("admin:ops"))):
    if not oncall.remove(shift_id):
        raise HTTPException(404, "shift_not_found")
    return {"id": shift_id, "status": "deleted"}


@router.get("/api/oncall/current")
def current_oncall(user_id: int = Depends(current_user)):
    return oncall.snapshot()
