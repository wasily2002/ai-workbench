"""本机文件编辑 HTTP 面（R27）。前缀 `/api/fs` 与既有的文档上传 `/api/files` 区分开。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import fs_edit

router = APIRouter(prefix="/api/fs", tags=["fs-edit"])


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except fs_edit.FsError as e:
        code = {"not_found": 404, "outside_roots": 403, "digest_mismatch": 409,
                "binary": 415, "path_required": 400, "is_a_dir": 400, "not_a_dir": 400}.get(e.code, 400)
        raise HTTPException(code, e.code)


@router.get("/roots")
def roots():
    return {"roots": [str(r) for r in fs_edit.roots()], "stats": fs_edit.stats()}


@router.get("/list")
def list_dir(path: str):
    return _wrap(fs_edit.list_dir, path)


@router.get("/read")
def read(path: str):
    return _wrap(fs_edit.read_text, path)


@router.post("/write")
def write(body: dict):
    path = (body.get("path") or "").strip()
    content = body.get("content")
    if content is None:
        raise HTTPException(400, "content_required")
    return _wrap(fs_edit.write_text, path, content,
                 expect_digest=body.get("expect_digest"),
                 actor=body.get("actor") or "workbench")


@router.post("/mkdir")
def mkdir(body: dict):
    return _wrap(fs_edit.mkdir, (body.get("path") or "").strip())


@router.get("/history")
def history(path: str = "", limit: int = 50):
    return {"edits": fs_edit.history(path, limit)}
