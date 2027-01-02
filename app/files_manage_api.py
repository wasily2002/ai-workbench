"""R249：文件管理器的 HTTP 面。前缀 `/api/fm`（file manager），与 `/api/fs`（单文件编辑）
和 `/api/files`（图书馆上传）分开：三者管的不是一件事，混在一起以后没人分得清。
"""
from __future__ import annotations

import io
import shutil
import tempfile
import urllib.parse
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, StreamingResponse

from app import files_manage as fm
from app import fm_ai, fs_conns, fs_edit
import app.fm_skills  # noqa: F401  副作用：把 fm.* 只读技能注册进副驾

router = APIRouter(prefix="/api/fm", tags=["file-manager"])

CODE = {"not_found": 404, "outside_roots": 403, "not_a_dir": 400, "is_a_dir": 400,
        "bad_name": 400, "exists": 409, "bad_dest": 400, "too_large": 413,
        "not_restorable": 400, "sftp_unavailable": 501, "conn_failed": 502,
        "bad_proto": 400, "bad_host": 400, "too_many": 413, "too_big": 413}


def _wrap(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except fs_edit.FsError as e:
        raise HTTPException(CODE.get(e.code, 400), e.message)


# ---------------------------------------------------------------- 浏览
@router.get("/roots")
def roots():
    return fm.roots()


@router.get("/list")
def list_dir(path: str = "", sort: str = "name", asc: bool = True, hidden: bool = False):
    return _wrap(fm.list_dir, path, sort, asc, hidden)


@router.get("/stat")
def stat(path: str, deep: bool = True):
    return _wrap(fm.stat_path, path, deep)


@router.get("/search")
def search(path: str = "", q: str = "", kind: str = "", days: int = 0,
           min_size: int = 0, limit: int = 200):
    return _wrap(fm.search, path, q, kind, days, min_size, limit)


@router.get("/stats")
def stats(path: str = ""):
    return _wrap(fm.type_stats, path)


# ---------------------------------------------------------------- 动作
@router.post("/mkdir")
def mkdir(body: dict):
    return _wrap(fm.mkdir, (body.get("path") or "").strip(), (body.get("name") or "").strip(),
                 actor=body.get("actor") or "file-manager")


@router.post("/rename")
def rename(body: dict):
    return _wrap(fm.rename, (body.get("path") or "").strip(), (body.get("name") or "").strip(),
                 actor=body.get("actor") or "file-manager")


@router.post("/copy")
def copy_paths(body: dict):
    return _wrap(fm.copy_paths, body.get("sources") or [], (body.get("dest_dir") or "").strip(),
                 on_conflict=body.get("on_conflict") or "rename",
                 actor=body.get("actor") or "file-manager")


@router.post("/move")
def move_paths(body: dict):
    return _wrap(fm.move_paths, body.get("sources") or [], (body.get("dest_dir") or "").strip(),
                 on_conflict=body.get("on_conflict") or "rename",
                 actor=body.get("actor") or "file-manager")


@router.post("/delete")
def delete(body: dict):
    return _wrap(fm.delete_paths, body.get("paths") or [],
                 actor=body.get("actor") or "file-manager")


@router.get("/trash")
def trash(limit: int = 50):
    return fm.trash_list(limit)


@router.post("/restore")
def restore(body: dict):
    return _wrap(fm.restore, int(body.get("edit_id") or 0),
                 actor=body.get("actor") or "file-manager")


@router.get("/download")
def download(path: str):
    """单文件下载（浏览器会存到你默认的下载位置；服务器上的原件不动）。"""
    def _get():
        p = fs_edit.resolve(path, must_exist=True)
        if p.is_dir():
            raise fs_edit.FsError("is_a_dir", "这是目录，请用「打包下载」")
        return p
    p = _wrap(_get)
    return FileResponse(str(p), filename=p.name)


@router.post("/zip")
def zip_paths(body: dict):
    """多选打包下载：在内存里压一个 zip，不落盘、不留垃圾。"""
    paths = body.get("paths") or []
    if not paths:
        raise HTTPException(400, "paths_required")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in paths:
            try:
                p = fs_edit.resolve(s, must_exist=True)
            except fs_edit.FsError:
                continue
            if p.is_dir():
                for child in p.rglob("*"):
                    if child.is_file():
                        z.write(str(child), arcname=str(Path(p.name) / child.relative_to(p)))
            else:
                z.write(str(p), arcname=p.name)
    buf.seek(0)
    name = "打包下载.zip"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition":
                                      "attachment; filename*=UTF-8''"
                                      + urllib.parse.quote(name)})


@router.post("/upload")
async def upload(dest: str, files: list[UploadFile] = File(...)):
    """把文件拖进某个目录。同名自动加 (2)，绝不覆盖原文件。

    大文件走分块读（`uf.read(n)` 一次 1 MB），不把整个文件塞进内存。
    """
    if not (dest or "").strip():
        raise HTTPException(400, "dest_required")
    out = []
    for uf in files:
        state = {"done": False}

        async def aread(n: int, _uf=uf):
            return await _uf.read(n)

        # save_upload 要同步读取器；这里把 async 读缓冲成同步块（文件走临时落盘再搬）
        try:
            tmp = Path(tempfile.mkdtemp(prefix="wbupload_")) / "part.bin"
            size = 0
            with open(str(tmp), "wb") as fh:
                while True:
                    chunk = await aread(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > fm.MAX_UPLOAD_BYTES:
                        raise fm.FsError("too_large",
                                         f"单个文件超过 {fm.MAX_UPLOAD_BYTES // (1024 * 1024)} MB：{uf.filename}")
                    fh.write(chunk)
            with open(str(tmp), "rb") as fh:
                def stream(n: int, _fh=fh):
                    return _fh.read(n)
                r = fm.save_upload(dest, uf.filename or "upload.bin", stream=stream)
            shutil.rmtree(str(tmp.parent), ignore_errors=True)
            out.append({**r, "name": uf.filename})
        except fs_edit.FsError as e:
            out.append({"ok": False, "name": uf.filename, "error": e.message})
        except Exception as e:
            out.append({"ok": False, "name": uf.filename, "error": f"{type(e).__name__}: {e}"})
    return {"ok": all(x.get("ok") for x in out), "items": out}


# ---------------------------------------------------------------- AI 指令
@router.post("/ai")
def ai_plan(body: dict):
    return _wrap(fm_ai.plan, (body.get("text") or "").strip(), (body.get("scope") or "").strip())


@router.post("/ai/run")
def ai_run(body: dict):
    return fm_ai.execute(body.get("steps") or [], actor=body.get("actor") or "ai")


# ---------------------------------------------------------------- 远程位置（导入源）
@router.get("/conns")
def conns():
    return fs_conns.list_conns()


@router.post("/conns")
def conn_save(body: dict):
    return _wrap(fs_conns.save_conn, body)


@router.delete("/conns/{cid}")
def conn_del(cid: int):
    return fs_conns.del_conn(cid)


@router.post("/conns/{cid}/test")
def conn_test(cid: int):
    return fs_conns.test_conn(cid)


@router.get("/conns/{cid}/list")
def conn_list(cid: int, path: str = ""):
    return _wrap(fs_conns.remote_list, cid, path)


@router.post("/conns/{cid}/pull")
def conn_pull(cid: int, body: dict):
    return _wrap(fs_conns.pull, cid, body.get("remote_paths") or [],
                 (body.get("local_dir") or "").strip(), recurse=bool(body.get("recurse", True)))
