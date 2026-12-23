"""R76 认知层 HTTP 接口（自动被 app.main 的 *_api 自动挂载）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app import cognition

router = APIRouter(prefix="/api/cognition", tags=["cognition"])


class JudgeIn(BaseModel):
    text: str
    session_id: int | None = None
    save: bool = True


class OutcomeIn(BaseModel):
    id: int
    ok: bool


class MemoryIn(BaseModel):
    key: str
    value: str
    source_uri: str = ""
    ttl: int = 0


@router.post("/judge")
def judge(body: JudgeIn):
    if not body.text.strip():
        raise HTTPException(400, "empty_text")
    return cognition.judge(body.text, session_id=body.session_id, save=body.save)


@router.post("/outcome")
def outcome(body: OutcomeIn):
    try:
        return cognition.outcome(body.id, body.ok)
    except ValueError:
        raise HTTPException(404, "log_not_found")


@router.get("/stats")
def stats(limit: int = Query(200, ge=1, le=2000)):
    return cognition.stats(limit)


@router.post("/memory")
def remember(body: MemoryIn):
    if not body.key.strip():
        raise HTTPException(400, "empty_key")
    return cognition.remember(body.key, body.value, body.source_uri, body.ttl)


@router.get("/memory")
def recall(q: str = Query(..., min_length=1), k: int = Query(5, ge=1, le=50)):
    return {"q": q, "hits": cognition.recall(q, k)}


@router.delete("/memory/{mid}")
def forget(mid: int):
    return cognition.forget(mid)
