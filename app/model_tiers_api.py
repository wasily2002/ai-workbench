# -*- coding: utf-8 -*-
"""R198：模型分层的 HTTP 口（拆解层 / 执行层）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import model_tiers

router = APIRouter(prefix="/api/model-tiers", tags=["model-tiers"])


@router.get("")
def get_status():
    return model_tiers.status()


@router.post("/save")
def save(body: dict):
    return model_tiers.save(body or {})


@router.post("/split")
def split(body: dict):
    need = (body.get("need") or "").strip()
    if not need:
        raise HTTPException(400, "need_required")
    return model_tiers.split(need, body.get("ctx") or "")


@router.post("/do")
def do(body: dict):
    need = (body.get("need") or "").strip()
    if not need:
        raise HTTPException(400, "need_required")
    return model_tiers.do(need, body.get("ctx") or "")
