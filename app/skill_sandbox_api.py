# -*- coding: utf-8 -*-
"""R197：技能沙箱的 HTTP 口。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app import skill_sandbox

router = APIRouter(prefix="/api/skills/sandbox", tags=["skills-sandbox"])


@router.get("/list")
def listing():
    return {"ok": True, "items": skill_sandbox.listing(),
            "home": str(skill_sandbox.SKILL_HOME),
            "store": str(skill_sandbox.STORE),
            "keep_days": skill_sandbox.KEEP_DAYS}


@router.post("/gc")
def gc():
    """清 7 天没动过的沙箱目录。UI 上有个「清沙箱」按钮，手动点也行。"""
    return skill_sandbox.gc()


@router.post("/fetch")
def fetch(body: dict):
    r = skill_sandbox.fetch((body.get("repo") or "").strip(), force=bool(body.get("force")))
    if not r.get("ok"):
        raise HTTPException(400, r.get("detail") or r.get("error") or "fetch_failed")
    return r


@router.get("/{slug}/inspect")
def inspect(slug: str):
    r = skill_sandbox.inspect(slug)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error") or "not_found")
    return r


@router.post("/{slug}/probe")
def probe(slug: str, body: dict | None = None):
    run = True if body is None else bool(body.get("run_entry", True))
    r = skill_sandbox.probe(slug, run_entry=run)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error") or "not_found")
    return r


@router.get("/{slug}/verdict")
def verdict(slug: str):
    r = skill_sandbox.verdict(slug)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error") or "not_found")
    return r


@router.post("/{slug}/promote")
def promote(slug: str, body: dict | None = None):
    b = body or {}
    if not b.get("confirm"):
        return {"ok": False, "error": "need_confirm",
                "detail": "要装进技能库，请点确认（AI 可以自己判断，但不能自己给自己装插件）"}
    return skill_sandbox.promote(slug, cand_id=b.get("cand_id"), kind=b.get("kind") or "info")


@router.post("/auto")
def auto(body: dict):
    """一句话：缺什么能力 → 自己搜、自己挑、沙箱实测、通过才装。confirm=false 只体检不装。"""
    need = (body.get("need") or "").strip()
    if not need:
        raise HTTPException(400, "need_required")
    if not body.get("confirm"):
        # 干跑：只挑和测，不 promote
        r = skill_sandbox.auto(need, k=int(body.get("k") or 6), tries=int(body.get("tries") or 3))
        if r.get("ok"):
            r["adopted"] = None
            r["dry_run"] = True
            r["detail"] = "体检通过（%s），但还没装。" % r.get("picked")
        return r
    return skill_sandbox.auto(need, k=int(body.get("k") or 6), tries=int(body.get("tries") or 3))
