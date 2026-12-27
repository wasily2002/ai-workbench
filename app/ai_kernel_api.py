"""R179 · AI 内核接口：状态 / 路由 / 金标集 / 自我迭代 / 版本回滚。"""
from __future__ import annotations

from pydantic import BaseModel
from fastapi import APIRouter

from app import ai_kernel

router = APIRouter()


class RouteIn(BaseModel):
    q: str = ""
    debug: bool = False


class SeedIn(BaseModel):
    rows: list[dict] = []


class IterateIn(BaseModel):
    allow_model: bool = True
    max_new: int = 6


@router.get("/api/ai/kernel/status")
def kernel_status():
    return {"ok": True, **ai_kernel.status()}


@router.post("/api/ai/kernel/route")
def kernel_route(b: RouteIn):
    return {"ok": True, **ai_kernel.route(b.q, debug=b.debug)}


@router.get("/api/ai/kernel/cases")
def kernel_cases():
    return {"ok": True, "items": ai_kernel.cases_list()}


@router.post("/api/ai/kernel/cases")
def kernel_seed(b: SeedIn):
    rows = [(r.get("query", ""), r.get("expect_tool", ""), r.get("note", "")) for r in b.rows
            if r.get("query") and r.get("expect_tool")]
    return {"ok": True, "n": ai_kernel.seed_cases(rows)}


@router.post("/api/ai/kernel/iterate")
def kernel_iterate(b: IterateIn):
    return {"ok": True, **ai_kernel.iterate(allow_model=b.allow_model, max_new=max(1, min(b.max_new, 12)))}


@router.get("/api/ai/kernel/versions")
def kernel_versions():
    return {"ok": True, "items": ai_kernel.versions()}


@router.post("/api/ai/kernel/versions/{vid}/activate")
def kernel_activate(vid: int):
    return ai_kernel.activate(vid)
