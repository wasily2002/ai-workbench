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
                "binary": 415, "path_required": 400, "is_a_dir": 400, "not_a_dir": 400,
                # R36：重名/目标已存在属于冲突，回收站里没有/不是删除记录属于没找到
                "exists": 409, "ambiguous": 409, "bad_name": 400,
                "not_restorable": 400}.get(e.code, 400)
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


# ---------------- R36：重命名 / 移动 / 删除（软删进回收站）/ 找文件 ----------------

@router.get("/find")
def find(name: str, limit: int = 20):
    """按文件名找（不带路径也行），给编辑器与副驾共用。"""
    return {"name": name, "hits": fs_edit.find(name, limit)}


@router.post("/rename")
def rename(body: dict):
    return _wrap(fs_edit.rename, (body.get("path") or "").strip(),
                 (body.get("name") or "").strip(), actor=body.get("actor") or "workbench")


@router.post("/move")
def move(body: dict):
    return _wrap(fs_edit.move, (body.get("path") or "").strip(),
                 (body.get("dest_dir") or "").strip(), actor=body.get("actor") or "workbench")


@router.post("/delete")
def delete(body: dict):
    return _wrap(fs_edit.delete, (body.get("path") or "").strip(),
                 actor=body.get("actor") or "workbench")


@router.post("/restore")
def restore(body: dict):
    return _wrap(fs_edit.restore, int(body.get("edit_id") or 0),
                 actor=body.get("actor") or "workbench")
