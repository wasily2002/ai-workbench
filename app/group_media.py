"""群里的图片与文件（R56）。

IM 的基线是「能发图、能发文件」：图片要能直接看（缩略），文件要能下载。
二进制不放数据库——落盘到工作区 `group_media/<gid>/`，库里只存一份 `media` JSON，
页面靠 `/api/group/groups/{gid}/media/{name}` 取。
"""

from __future__ import annotations

import hashlib
import io
import os
from datetime import datetime, timezone
from pathlib import Path

from app.config import Settings

WORKBENCH_WORKSPACE = Settings.WORKBENCH_WORKSPACE

MAX_UPLOAD = 20 * 1024 * 1024
MAX_AV = 60 * 1024 * 1024          # R61：语音/视频放宽到 60 MB
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VOICE_EXT = {".webm", ".ogg", ".oga", ".opus", ".mp3", ".wav", ".m4a", ".aac"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm.video"}   # .webm 默认按语音判，视频用 name 提示
THUMB_MAX = (520, 520)


def media_root(gid: int) -> Path:
    d = Path(WORKBENCH_WORKSPACE) / "group_media" / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name: str) -> str:
    return os.path.basename((name or "file").replace("\\", "/")).strip() or "file"


def save(gid: int, filename: str, data: bytes, hint: str = "") -> dict:
    """落盘并返回可入库的 media 描述（含缩略图与尺寸）。

    `hint` 是前端给的类型提示（`voice` / `video` / `image`）：浏览器录出来的语音是
    `.webm`、录屏也可能叫 `.webm`，光看后缀分不出来，所以让调用方说了算；
    没说时按后缀猜。
    """
    from PIL import Image

    if not data:
        raise ValueError("empty")
    name = _safe_name(filename)
    ext = Path(name).suffix.lower()
    kind_hint = (hint or "").strip().lower()
    limit = MAX_AV if (kind_hint in ("voice", "video") or ext in (VOICE_EXT | {".mp4", ".mov"})) else MAX_UPLOAD
    if len(data) > limit:
        raise ValueError("too_large")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    digest = hashlib.sha1(data).hexdigest()[:8]
    stored = f"{stamp}_{digest}{ext}" if ext else f"{stamp}_{digest}"
    d = media_root(gid)
    target = d / stored
    target.write_bytes(data)

    if kind_hint in ("voice", "video", "image", "file"):
        kind = kind_hint
    elif ext in IMAGE_EXT:
        kind = "image"
    elif ext in VOICE_EXT:
        kind = "voice"
    elif ext in (".mp4", ".mov", ".m4v"):
        kind = "video"
    else:
        kind = "file"
    media = {"name": name, "size": len(data), "stored": stored,
             "url": f"/api/group/groups/{gid}/media/{stored}",
             "kind": kind}
    if kind == "image":
        try:
            im = Image.open(io.BytesIO(data))
            media["w"], media["h"] = im.size
            im.thumbnail(THUMB_MAX)
            thumb = d / f"t_{Path(stored).stem}.png"
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            im.save(thumb, "PNG")
            media["thumb_url"] = f"/api/group/groups/{gid}/media/{thumb.name}"
        except Exception:
            # 图片坏了也不拦：当文件发出去，总比发不出去好
            media["kind"] = "file"
    return media


def resolve(gid: int, name: str) -> Path | None:
    """只允许取本群目录里的文件，路径穿越直接判空。"""
    name = _safe_name(name)
    if not name or name in (".", ".."):
        return None
    p = (media_root(gid) / name).resolve()
    root = media_root(gid).resolve()
    if root not in p.parents:
        return None
    return p if p.exists() else None
