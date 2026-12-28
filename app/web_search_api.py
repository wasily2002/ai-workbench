# -*- coding: utf-8 -*-
"""R195：联网搜索的 HTTP 面。"""
from fastapi import APIRouter

from app import web_search as W

router = APIRouter()


@router.get("/api/web/search")
def api_search(q: str, k: int = 5):
    return W.search(q, k=k)


@router.get("/api/web/fetch")
def api_fetch(url: str, limit: int = 4000):
    return W.fetch_page(url, limit=limit)


@router.get("/api/web/self-test")
def api_self(q: str = "惠州 天气"):
    """设置页/自检用：一次说清每个源的状态。"""
    return W.search(q, k=3)
