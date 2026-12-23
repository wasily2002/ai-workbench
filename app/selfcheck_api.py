"""R93：`GET /api/selfcheck` —— 五类降级的统一出口（schema/中继/模型/语料/任务）。"""
from __future__ import annotations

from fastapi import APIRouter

from app import selfcheck

router = APIRouter(prefix="/api", tags=["selfcheck"])


@router.get("/selfcheck")
def get_selfcheck():
    """只读体检。面板、脚本、验收矩阵都读这一处，不再各自去问各模块。"""
    return selfcheck.run()
