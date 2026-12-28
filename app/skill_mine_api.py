"""R193：技能外采的 HTTP 接口。自动挂载（main.py 扫 `*_api` + `router`）。"""
from fastapi import APIRouter

from app import skill_mine

router = APIRouter()


@router.get("/api/skills/mine/gaps")
def api_gaps(limit: int = 8):
    """能驱动检索的缺口：每条带"翻译成的 GitHub 检索词"，让人先看清要搜什么。"""
    return {"ok": True, "gaps": skill_mine.open_gaps(limit=limit)}


@router.post("/api/skills/mine/search")
def api_search(body: dict | None = None):
    b = body or {}
    r = skill_mine.mine(query=b.get("query") or None,
                        k=int(b.get("k") or 8),
                        gap_id=b.get("gap_id"),
                        max_queries=int(b.get("max_queries") or 2))
    return r


@router.get("/api/skills/mine/candidates")
def api_candidates(state: str = "new", limit: int = 40):
    return {"ok": True, "state": state, "items": skill_mine.candidates(state=state, limit=limit)}


@router.post("/api/skills/mine/adopt")
def api_adopt(body: dict):
    r = skill_mine.adopt(int(body.get("id") or 0),
                         kind=(body.get("kind") or "info"),
                         spec=body.get("spec") or None,
                         enabled=body.get("enabled"))
    return r


@router.post("/api/skills/mine/reject")
def api_reject(body: dict):
    return skill_mine.reject(int(body.get("id") or 0))


@router.get("/api/skills/ext")
def api_ext():
    return {"ok": True, "items": skill_mine.list_ext()}


@router.post("/api/skills/ext/update")
def api_ext_update(body: dict):
    return skill_mine.set_ext(body.get("sid") or "",
                              enabled=body.get("enabled"),
                              spec=body.get("spec"),
                              kind=body.get("kind"))


@router.post("/api/skills/ext/drop")
def api_ext_drop(body: dict):
    return skill_mine.drop_ext(body.get("sid") or "")
