"""热更新（hot update）链路：页面自己换代，不重启服务、不手动刷新。

前端 `hud/universe3d.html` 起来之后按 `?hot=1`（本机默认开）每 3 s 问一次
`GET /api/hud/version`；拿到与启动时不同的 `ver` 就把站位/视角写进 sessionStorage、
`location.replace()` 到带新 `v=` 的同一地址，回来再把站位放回去。

为什么不需要重启 uvicorn：`/hud` 是 StaticFiles 挂载，文件改完下一次请求就是新内容；
本接口只是把"文件变了"这件事变成一个可被前端轮询的信号。

`--reload` 另外负责 app/*.py 的热重载（见 scripts/serve_dev.ps1）；两者合起来就是
"改文件 → 页面自己换到新版本，人和相机都不用重新走一遍"。
"""
import hashlib
import os
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()

HUD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "hud")
DEFAULT_FILE = "universe3d.html"


def _file_ver(name: str) -> dict | None:
    """按内容 sha1 算版本（mtime 会被 git checkout / 复制整片刷新，内容不会骗人）。"""
    base = os.path.basename(name or DEFAULT_FILE)
    path = os.path.join(HUD_DIR, base)
    if not os.path.isfile(path):
        return None
    h = hashlib.sha1()
    size = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            size += len(b)
            h.update(b)
    st = os.stat(path)
    return {
        "file": base,
        "size": size,
        "mtime": round(st.st_mtime, 3),
        "ver": h.hexdigest()[:12],
    }


@router.get("/api/hud/version")
def hud_version(path: str = DEFAULT_FILE, all: int = 0):
    """一个文件 → 一个 ver；`all=1` 把 hud 下所有 html 一起报（多页一起换代的入口）。

    只认 `hud/` 下的直接文件名（`os.path.basename`），不接受子路径，避免穿越。
    """
    if all:
        items = {}
        try:
            names = [n for n in os.listdir(HUD_DIR) if n.endswith(".html")]
        except OSError:
            names = []
        for n in sorted(names):
            v = _file_ver(n)
            if v:
                items[v["file"]] = v
        # 组合版本：任何一个文件变了，组合版本就变
        mix = hashlib.sha1("|".join(f"{k}:{v['ver']}" for k, v in sorted(items.items())).encode()).hexdigest()[:12]
        return JSONResponse({"ver": mix, "files": items, "now": round(time.time(), 3)},
                            headers={"Cache-Control": "no-store"})
    v = _file_ver(path)
    if not v:
        return JSONResponse({"detail": "file_not_found", "path": os.path.basename(path or "")},
                            status_code=404, headers={"Cache-Control": "no-store"})
    v["now"] = round(time.time(), 3)
    return JSONResponse(v, headers={"Cache-Control": "no-store"})
