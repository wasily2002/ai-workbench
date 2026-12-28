"""R194：自升级的 HTTP 面（自动挂载：main.py 扫 *_api.py + router）。"""
from fastapi import APIRouter

from app import self_upgrade as SU

router = APIRouter()


@router.get("/api/ai/selfup/summary")
def api_summary():
    return {"ok": True, **SU.summary()}


@router.get("/api/ai/selfup/list")
def api_list(status: str = "", limit: int = 30):
    return {"ok": True, "items": SU.listing(status=status, limit=limit)}


@router.post("/api/ai/selfup/propose")
def api_propose(body: dict):
    """把一句话解析成提案（不生效）。对话里也会自动走这条路。"""
    text = (body or {}).get("text") or ""
    p = SU.propose(text, (body or {}).get("session_id"))
    if not p:
        return {"ok": False, "error": "not_an_upgrade_command",
                "detail": "这句不像是要我改自己的指令。试试：「以后我说出货就是导出报表」" +
                          " / 「说话再简短点」/「以后读数默认 200 行」"}
    return {"ok": True, "proposal": p}


@router.post("/api/ai/selfup/apply")
def api_apply(body: dict):
    """确认生效。必须显式 confirm=true。"""
    return SU.apply(int((body or {}).get("id") or 0), confirm=bool((body or {}).get("confirm")))


@router.post("/api/ai/selfup/reject")
def api_reject(body: dict):
    return SU.reject(int((body or {}).get("id") or 0))


@router.post("/api/ai/selfup/rollback")
def api_rollback(body: dict):
    return SU.rollback(int((body or {}).get("id") or 0))
