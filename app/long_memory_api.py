# -*- coding: utf-8 -*-
"""R199：长记忆 API。

- `GET  /api/long-memory`            状态 + 最近若干条（`?q=` 走检索）
- `POST /api/long-memory/remember`   {text, pinned}
- `POST /api/long-memory/recall`     {q, k}
- `POST /api/long-memory/forget`     {id}
- `POST /api/long-memory/clear`      {keep_pinned}
- `POST /api/long-memory/backfill`   {limit}
"""
from fastapi import APIRouter, Body

from app import long_memory as LM

router = APIRouter(prefix="/api/long-memory", tags=["long-memory"])


@router.get("")
def overview(q: str = "", limit: int = 20):
    st = LM.stats()
    st["items"] = LM.listing(limit=max(1, min(limit, 100)), q=q)
    if q:
        st["query"] = q
    return st


@router.post("/remember")
def remember(payload: dict = Body(...)):
    return LM.remember((payload.get("text") or ""),
                       kind=payload.get("kind") or "fact",
                       session_id=payload.get("session_id"),
                       pinned=bool(payload.get("pinned")))


@router.post("/recall")
def recall(payload: dict = Body(...)):
    return LM.recall((payload.get("q") or ""), k=int(payload.get("k") or 5))


@router.post("/forget")
def forget(payload: dict = Body(...)):
    mid = payload.get("id")
    if not isinstance(mid, int):
        return {"ok": False, "error": "id 必须是整数"}
    return LM.forget(mid)


@router.post("/clear")
def clear(payload: dict = Body(default={})):
    return LM.clear(keep_pinned=bool((payload or {}).get("keep_pinned", True)))


@router.post("/backfill")
def backfill(payload: dict = Body(default={})):
    return LM.backfill(limit=int((payload or {}).get("limit") or 400))
