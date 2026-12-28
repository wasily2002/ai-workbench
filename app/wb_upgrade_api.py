"""R194：工作台升级的 HTTP 面。"""
from fastapi import APIRouter

from app import wb_upgrade as U

router = APIRouter()


@router.get("/api/wb/version")
def api_version():
    return U.version_info()


@router.get("/api/wb/check")
def api_check():
    return U.check()


@router.post("/api/wb/upgrade")
def api_upgrade(body: dict):
    return U.apply(confirm=bool((body or {}).get("confirm")))
