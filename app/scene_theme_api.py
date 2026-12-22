"""场景主题 HTTP 面（R50）。前缀 `/api/scene`。

三条入口对应三种「改场景」的方式：
- 选预设：`GET /api/scene/themes?world_id=` 里的 `presets`；
- 贴一张图：`POST /api/scene/themes/from_image`（URL 或 base64 都行，服务端下载/解码后提取配色）；
- 说一句话：`POST /api/scene/themes/refine`（关键词规则必生效，本机模型负责命名与解读）。

生效关系：一个世界只有一个 active 主题，前端进地表时拉这一份；不带 active 就是引擎默认外观。
"""

from __future__ import annotations

import base64
import binascii
import re

import httpx
from fastapi import APIRouter, HTTPException, Query, Response

from app import scene_theme

router = APIRouter(prefix="/api/scene", tags=["scene-theme"])

MAX_IMAGE_BYTES = scene_theme.MAX_IMAGE_BYTES


def _sniff_ext(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return "png"


def _decode_data_url(s: str) -> bytes | None:
    m = re.match(r"^data:image/[a-zA-Z+]+;base64,(.+)$", (s or "").strip(), re.S)
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(1), validate=False)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "bad_base64")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image_too_large")
    return raw


def _fetch_image(url: str) -> bytes:
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        raise HTTPException(400, "image_url_must_be_http")
    try:
        with httpx.Client(timeout=12, follow_redirects=True,
                          headers={"User-Agent": "ai-workbench/scene-theme"}) as c:
            r = c.get(url)
    except Exception as e:
        raise HTTPException(400, f"image_fetch_failed: {type(e).__name__}")
    if r.status_code != 200:
        raise HTTPException(400, f"image_fetch_failed: http {r.status_code}")
    if len(r.content) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image_too_large")
    ct = (r.headers.get("content-type") or "").lower()
    if "image" not in ct:
        raise HTTPException(400, f"not_an_image: {ct or 'unknown'}")
    return r.content


@router.get("/themes")
def themes(world_id: str = Query("", description="世界 id；留空表示默认世界")):
    return scene_theme.list_themes(world_id)


@router.get("/themes/presets")
def presets():
    return {"presets": [{"name": p["name"], "theme": p["theme"]} for p in scene_theme.PRESETS]}


@router.get("/themes/active")
def get_active(world_id: str = ""):
    # 必须放在 /themes/{theme_id} 之前：FastAPI 按声明顺序匹配，否则 "active" 会被当成 id
    return {"theme": scene_theme.active_theme(world_id)}


@router.post("/themes/active")
def set_active(body: dict):
    world_id = (body.get("world_id") or "").strip()
    tid = body.get("theme_id")
    try:
        return scene_theme.set_active(world_id, None if tid in (None, "", 0) else int(tid))
    except KeyError:
        raise HTTPException(404, "theme_not_found")
    except (TypeError, ValueError):
        raise HTTPException(400, "bad_theme_id")


@router.get("/themes/{theme_id}")
def theme_detail(theme_id: int):
    t = scene_theme.get_theme(theme_id)
    if not t:
        raise HTTPException(404, "theme_not_found")
    return t


@router.get("/themes/{theme_id}/image")
def theme_image(theme_id: int):
    got = scene_theme.image_bytes(theme_id)
    if not got:
        raise HTTPException(404, "no_image")
    data, mime = got
    return Response(content=data, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})


@router.post("/themes")
def save(body: dict):
    theme = body.get("theme") or {}
    world_id = (body.get("world_id") or "").strip()
    source = (body.get("source") or "manual").strip()[:16]
    try:
        return scene_theme.save_theme(world_id, theme, source=source)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/themes/from_image")
def from_image(body: dict):
    """贴一张图 → 一套主题。image_url 与 image_b64 二选一。"""
    world_id = (body.get("world_id") or "").strip()
    name = (body.get("name") or "").strip()
    raw = None
    b64 = body.get("image_b64") or body.get("image") or ""
    if isinstance(b64, str) and b64.strip():
        raw = _decode_data_url(b64) if b64.strip().startswith("data:") else None
        if raw is None:
            try:
                raw = base64.b64decode(b64, validate=False)
            except (binascii.Error, ValueError):
                raise HTTPException(400, "bad_base64")
    elif body.get("image_url"):
        raw = _fetch_image(body["image_url"])
    if not raw:
        raise HTTPException(400, "image_required")
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image_too_large")
    try:
        pal = scene_theme.analyze_image(raw)
    except Exception as e:
        raise HTTPException(400, f"image_decode_failed: {type(e).__name__}")
    th = scene_theme.theme_from_palette(pal, name or "图生场景")
    if body.get("prompt"):
        th, meta = scene_theme.refine(th, str(body["prompt"]), use_ai=bool(body.get("use_ai", True)))
    else:
        meta = {"rule_hits": [], "applied": [], "ai": False, "degraded": False, "prompt": ""}
    saved = scene_theme.save_theme(world_id, th, source="image", image=raw,
                                   palette=pal, image_ext=_sniff_ext(raw))
    saved["palette"] = pal
    saved["meta"] = meta
    return saved


@router.post("/themes/refine")
def refine(body: dict):
    """一句话改场景。不落库，返回新主题给前端预览；要保存再调 POST /themes。"""
    th = body.get("theme") or {}
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "prompt_required")
    out, meta = scene_theme.refine(th, prompt, use_ai=bool(body.get("use_ai", True)))
    return {"theme": out, "meta": meta}


@router.delete("/themes/{theme_id}")
def drop(theme_id: int):
    if not scene_theme.delete_theme(theme_id):
        raise HTTPException(404, "theme_not_found")
    return {"deleted": theme_id}
