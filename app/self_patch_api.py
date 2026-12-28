# -*- coding: utf-8 -*-
"""R195：补丁闸门的 HTTP 口。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app import self_patch

router = APIRouter(prefix="/api/selfpatch", tags=["selfpatch"])


@router.get("/summary")
def summary():
    return {"ok": True, **self_patch.summary()}


@router.get("/list")
def listing(status: str = Query("", max_length=24), limit: int = Query(20, le=100)):
    return {"ok": True, "items": self_patch.listing(status, limit)}


@router.get("/{pid}")
def one(pid: int):
    it = self_patch.get(pid)
    if not it:
        raise HTTPException(404, "not_found")
    return {"ok": True, "patch": it}


@router.post("/propose")
def propose(body: dict):
    """body = {edits:[{path,find,replace}], why?, session_id?} 或 {text:"打个补丁：..."}"""
    if body.get("text"):
        return self_patch.propose_from_text(str(body["text"]), body.get("session_id"))
    return self_patch.propose(body.get("edits"), why=body.get("why") or "",
                              session_id=body.get("session_id"),
                              source_text=body.get("source_text") or "")


@router.post("/{pid}/verify")
def verify(pid: int):
    return self_patch.verify(pid)


@router.post("/{pid}/apply")
def apply(pid: int, body: dict | None = None):
    return self_patch.apply(pid, confirm=bool((body or {}).get("confirm")))


@router.post("/{pid}/rollback")
def rollback(pid: int):
    return self_patch.rollback(pid)


@router.post("/{pid}/reject")
def reject(pid: int):
    return self_patch.reject(pid)
