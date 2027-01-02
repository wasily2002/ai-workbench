"""R249：文件管理器后端。给「文件」页做 Windows 资源管理器那套动作，并给 AI 用同一套动作。

三条硬约束（用户口径，别在这轮破）：
1. **一切操作只在授权根目录内**（`fs_edit.roots()`，默认 `D:\\wasily-work`）。路径一律走
   `fs_edit.resolve`，越界直接 403，不做「猜一个相近路径」。
2. **不改变原始文件位置**。这条主要指导入：从 FTP/SFTP/WebDAV 拉文件是**复制一份到本地你指定的
   目录**，远程那份原地不动；本地已有文件也不会被「整理」到别处，除非你点名移动。
3. **删除只进回收站**（`~/.ai-workbench/filedelete/`），目录也一样——整个目录搬过去，
   `restore` 搬回来。工作台里没有「彻底删除」按钮。

与 `fs_edit` 的分工：`fs_edit` 是「一个文件的编辑与审计」，这边是「一批条目的管理」。
审计仍写同一张 `file_edits` 表，所以「谁在什么时候动了什么」只有一份记录。
"""
from __future__ import annotations

import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from app import fs_edit
from app.fs_edit import FsError

TRASH_DIR = fs_edit.TRASH_DIR
MAX_UPLOAD_BYTES = 512 * 1024 * 1024      # 单个文件 512 MB（本机工具，不需要更严）
DEEP_STAT_BUDGET = 4000                   # 目录大小统计最多数这么多个文件，防止点一下卡半天

# 给界面用的「类型」——按扩展名分，和 Windows 里「类型」列一个意思，但按本工作台的习惯命名
KIND = {
    "图片": {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".ico", ".tif", ".tiff"},
    "视频": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"},
    "音频": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"},
    "文档": {".md", ".txt", ".pdf", ".doc", ".docx", ".rtf", ".odt", ".epub"},
    "表格": {".xlsx", ".xls", ".csv", ".tsv", ".ods"},
    "幻灯": {".pptx", ".ppt", ".odp"},
    "压缩": {".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz", ".tgz"},
    "代码": {".py", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".scss", ".json", ".yml",
             ".yaml", ".ini", ".toml", ".sql", ".sh", ".ps1", ".bat", ".c", ".h", ".cpp", ".java",
             ".go", ".rs", ".php", ".vue", ".mdx"},
    "三维": {".glb", ".gltf", ".obj", ".stl", ".step", ".stp", ".igs", ".iges", ".fbx", ".ply"},
    "程序": {".exe", ".msi", ".dll", ".apk", ".dmg", ".deb", ".rpm"},
}


def kind_of(name: str, is_dir: bool = False) -> str:
    if is_dir:
        return "文件夹"
    ext = Path(name).suffix.lower()
    for k, exts in KIND.items():
        if ext in exts:
            return k
    return "文件" if not ext else ext.lstrip(".").upper() + " 文件"


def _ts(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return (f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}")
        n /= 1024.0
    return f"{n:.1f} TB"


# ---------------------------------------------------------------- 浏览
def roots() -> dict:
    out = []
    for r in fs_edit.roots():
        try:
            total, used, free = shutil.disk_usage(str(r))
        except OSError:
            total = used = free = 0
        out.append({"path": str(r), "name": r.name, "free": free, "total": total,
                    "free_text": _fmt_size(free), "total_text": _fmt_size(total)})
    return {"roots": out, "home": out[0]["path"] if out else ""}


def breadcrumbs(p: Path) -> list[dict]:
    """面包屑：从授权根开始往下切。根之上的一律不显示（免得露出盘符结构）。"""
    base = None
    for r in fs_edit.roots():
        try:
            p.relative_to(r)
            if base is None or len(str(r)) > len(str(base)):
                base = r
        except ValueError:
            continue
    if base is None:
        return [{"name": p.name or str(p), "path": str(p)}]
    crumbs = [{"name": base.name or str(base), "path": str(base)}]
    cur = base
    for part in p.relative_to(base).parts:
        cur = cur / part
        crumbs.append({"name": part, "path": str(cur)})
    return crumbs


def list_dir(path: str = "", sort: str = "name", asc: bool = True,
             show_hidden: bool = False, dirs_first: bool = True) -> dict:
    if not (path or "").strip():
        r = roots()
        path = r["home"]
    p = fs_edit.resolve(path, must_exist=True)
    if not p.is_dir():
        raise FsError("not_a_dir", f"不是目录：{p}")
    entries = []
    for child in p.iterdir():
        name = child.name
        if not show_hidden and (name.startswith(".") or name in ("__pycache__", "node_modules")):
            continue
        try:
            st = child.stat()
            is_dir = child.is_dir()
        except OSError:
            continue
        entries.append({
            "name": name, "path": str(child), "dir": is_dir,
            "size": 0 if is_dir else st.st_size, "size_text": "—" if is_dir else _fmt_size(st.st_size),
            "mtime": int(st.st_mtime), "mtime_text": _ts(st.st_mtime),
            "ext": "" if is_dir else child.suffix.lower(),
            "kind": kind_of(name, is_dir),
            "readonly": not os.access(str(child), os.W_OK),
        })
    key = {
        "name": lambda e: (not e["dir"]) if dirs_first else 0,
        "size": lambda e: e["size"],
        "mtime": lambda e: e["mtime"],
        "kind": lambda e: e["kind"],
    }.get(sort, None)

    def sk(e):
        d0 = (not e["dir"]) if dirs_first else 0
        if sort == "name":
            v = e["name"].lower()
        elif sort == "size":
            v = e["size"]
        elif sort == "mtime":
            v = e["mtime"]
        elif sort == "kind":
            v = (e["kind"], e["name"].lower())
        else:
            v = e["name"].lower()
        return (d0, v) if not (sort == "mtime" and not asc) else (d0, v)

    entries.sort(key=sk, reverse=not asc)
    if dirs_first:
        dirs = [e for e in entries if e["dir"]]
        files = [e for e in entries if not e["dir"]]
        if sort == "name":
            dirs.sort(key=lambda e: e["name"].lower(), reverse=not asc)
            files.sort(key=lambda e: e["name"].lower(), reverse=not asc)
        entries = dirs + files
    parent = None
    try:
        pp = p.parent
        fs_edit.resolve(str(pp))
        parent = str(pp) if pp != p else None
    except FsError:
        parent = None
    return {"path": str(p), "name": p.name or str(p), "parent": parent,
            "breadcrumbs": breadcrumbs(p), "entries": entries,
            "counts": {"dirs": sum(1 for e in entries if e["dir"]),
                       "files": sum(1 for e in entries if not e["dir"]),
                       "bytes": sum(e["size"] for e in entries)}}


def deep_size(p: Path, budget: int = DEEP_STAT_BUDGET) -> dict:
    """目录占用。超过预算就停，并明确告诉前端「这是下限」——不假装数完了。"""
    total = 0
    files = 0
    dirs = 0
    for root, dnames, fnames in os.walk(str(p)):
        dirs += len(dnames)
        for f in fnames:
            files += 1
            if files > budget:
                return {"bytes": total, "files": files, "dirs": dirs, "partial": True}
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                continue
    return {"bytes": total, "files": files, "dirs": dirs, "partial": False}


def stat_path(path: str, deep: bool = True) -> dict:
    p = fs_edit.resolve(path, must_exist=True)
    st = p.stat()
    out = {"path": str(p), "name": p.name, "dir": p.is_dir(),
           "size": 0 if p.is_dir() else st.st_size,
           "size_text": "—" if p.is_dir() else _fmt_size(st.st_size),
           "mtime": int(st.st_mtime), "mtime_text": _ts(st.st_mtime),
           "ctime_text": _ts(st.st_ctime),
           "kind": kind_of(p.name, p.is_dir()),
           "readonly": not os.access(str(p), os.W_OK),
           "ext": "" if p.is_dir() else p.suffix.lower()}
    if p.is_dir() and deep:
        d = deep_size(p)
        out.update({"deep_bytes": d["bytes"], "deep_text": _fmt_size(d["bytes"]),
                    "files": d["files"], "dirs": d["dirs"], "partial": d["partial"]})
    return out


# ---------------------------------------------------------------- 动作
def _safe_name(name: str) -> str:
    n = (name or "").strip().strip('"')
    if not n or n in (".", "..") or any(ch in n for ch in '\\/:*?"<>|\r\n\t'):
        raise FsError("bad_name", f"名字不合法：{name!r}")
    return n


def mkdir(path: str, name: str, actor: str = "file-manager") -> dict:
    parent = fs_edit.resolve(path, must_exist=True)
    if not parent.is_dir():
        raise FsError("not_a_dir", f"不是目录：{parent}")
    dst = fs_edit.resolve(str(parent / _safe_name(name)), must_exist=False)
    if dst.exists():
        raise FsError("exists", f"目标已存在：{dst.name}")
    dst.mkdir(parents=True)
    fs_edit._record(str(dst), "mkdir", actor=actor)
    return {"ok": True, "path": str(dst), "name": dst.name}


def rename(path: str, name: str, actor: str = "file-manager") -> dict:
    """改名（文件和目录都支持；`fs_edit.rename` 只收文件，这里补上目录）。"""
    src = fs_edit.resolve(path, must_exist=True)
    new = _safe_name(name)
    dst = fs_edit.resolve(str(src.parent / new), must_exist=False)
    if dst.exists():
        raise FsError("exists", f"目标已存在：{dst.name}")
    src.rename(dst)
    fs_edit._record(str(dst), "rename", actor=actor,
                    extra={"bytes_before": src.stat().st_size if src.exists() else 0})
    return {"ok": True, "path": str(dst), "from": str(src), "name": dst.name}


def _dedupe(dst: Path) -> Path:
    """目标已存在时给一个「名字 (2)」这样的新名字，不覆盖别人的东西。"""
    if not dst.exists():
        return dst
    stem, suffix = (dst.stem, dst.suffix) if dst.is_file() or dst.suffix else (dst.name, "")
    for i in range(2, 500):
        cand = dst.parent / f"{stem} ({i}){suffix}"
        if not cand.exists():
            return cand
    raise FsError("exists", f"重名太多：{dst.name}")


def copy_paths(sources: list[str], dest_dir: str, on_conflict: str = "rename",
               actor: str = "file-manager") -> dict:
    ddir = fs_edit.resolve(dest_dir, must_exist=True)
    if not ddir.is_dir():
        raise FsError("not_a_dir", f"不是目录：{ddir}")
    done, failed = [], []
    for s in sources or []:
        try:
            src = fs_edit.resolve(s, must_exist=True)
            # 只对目录拦「放进自己里面」：文件就在目标目录里复制一份是正常操作
            if src.is_dir() and (src == ddir or _is_inside(ddir, src)):
                raise FsError("bad_dest", f"不能把「{src.name}」复制到它自己里面")
            dst = ddir / src.name
            if dst.exists():
                if on_conflict == "skip":
                    failed.append({"path": str(src), "error": "已存在（按「跳过」处理）"})
                    continue
                dst = _dedupe(dst)
            if src.is_dir():
                shutil.copytree(str(src), str(dst))
            else:
                shutil.copy2(str(src), str(dst))
            fs_edit._record(str(dst), "copy", actor=actor,
                            extra={"bytes_before": _size_of(src), "from": str(src)})
            done.append({"from": str(src), "to": str(dst)})
        except FsError as e:
            failed.append({"path": s, "error": e.message})
        except OSError as e:
            failed.append({"path": s, "error": f"{type(e).__name__}: {e}"})
    return {"ok": not failed, "copied": done, "failed": failed}


def move_paths(sources: list[str], dest_dir: str, on_conflict: str = "rename",
               actor: str = "file-manager") -> dict:
    ddir = fs_edit.resolve(dest_dir, must_exist=True)
    if not ddir.is_dir():
        raise FsError("not_a_dir", f"不是目录：{ddir}")
    done, failed = [], []
    for s in sources or []:
        try:
            src = fs_edit.resolve(s, must_exist=True)
            if src.parent == ddir:
                failed.append({"path": str(src), "error": "已经在目标目录里"})
                continue
            if src.is_dir() and (src == ddir or _is_inside(ddir, src)):
                raise FsError("bad_dest", f"不能把「{src.name}」移动到它自己里面")
            dst = ddir / src.name
            if dst.exists():
                if on_conflict == "skip":
                    failed.append({"path": str(src), "error": "已存在（按「跳过」处理）"})
                    continue
                dst = _dedupe(dst)
            shutil.move(str(src), str(dst))
            fs_edit._record(str(dst), "move", actor=actor, extra={"from_path": str(src)})
            done.append({"from": str(src), "to": str(dst)})
        except FsError as e:
            failed.append({"path": s, "error": e.message})
        except OSError as e:
            failed.append({"path": s, "error": f"{type(e).__name__}: {e}"})
    return {"ok": not failed, "moved": done, "failed": failed}


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _size_of(p: Path) -> int:
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    return deep_size(p, budget=2000)["bytes"]


def delete_paths(paths: list[str], actor: str = "file-manager") -> dict:
    """删除 = 移进回收站。目录整棵搬，所以能原样搬回来。"""
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    done, failed = [], []
    for s in paths or []:
        try:
            src = fs_edit.resolve(s, must_exist=True)
            if src == Path(s).anchor:
                raise FsError("bad_dest", "不能删除根目录")
            tag = f"{int(time.time())}_{src.name}"
            dest = TRASH_DIR / tag
            i = 2
            while dest.exists():
                dest = TRASH_DIR / f"{tag} ({i})"
                i += 1
            shutil.move(str(src), str(dest))
            eid = fs_edit._record(str(src), "delete", actor=actor, backup=str(dest),
                                  extra={"bytes_before": _size_of(dest)})
            done.append({"path": str(src), "trash": str(dest), "edit_id": eid,
                         "dir": dest.is_dir()})
        except FsError as e:
            failed.append({"path": s, "error": e.message})
        except OSError as e:
            failed.append({"path": s, "error": f"{type(e).__name__}: {e}"})
    return {"ok": not failed, "deleted": done, "failed": failed}


def trash_list(limit: int = 50) -> dict:
    from app.db import get_conn
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, path, action, bytes_before, backup_path, actor, created_at FROM file_edits "
            "WHERE action='delete' ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()]
    for r in rows:
        r["exists"] = bool(r["backup_path"]) and Path(r["backup_path"]).exists()
        r["name"] = Path(r["path"]).name
        r["dir"] = bool(r["exists"]) and Path(r["backup_path"]).is_dir()
        r["size_text"] = _fmt_size(r["bytes_before"] or 0)
    return {"items": rows, "dir": str(TRASH_DIR)}


def restore(edit_id: int, actor: str = "file-manager") -> dict:
    """回收站还原。目录也能还原（`fs_edit.restore` 只判文件是否存在，这里放宽）。"""
    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM file_edits WHERE id=?", (int(edit_id),)).fetchone()
    if not row or row["action"] != "delete" or not row["backup_path"]:
        raise FsError("not_restorable", "这条记录不是可恢复的删除")
    src = Path(row["backup_path"])
    if not src.exists():
        raise FsError("not_found", f"回收站里已经没有：{src.name}")
    dst = fs_edit.resolve(row["path"], must_exist=False)
    if dst.exists():
        raise FsError("exists", f"原位置已经有同名条目：{dst.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    fs_edit._record(str(dst), "restore", actor=actor, extra={"from_path": str(src)})
    return {"ok": True, "path": str(dst), "dir": dst.is_dir()}


# ---------------------------------------------------------------- 搜索 / 统计
def search(scope: str = "", q: str = "", kind: str = "", days: int = 0,
           min_size: int = 0, limit: int = 200, budget_s: float = 6.0) -> dict:
    """按名字（含通配 *?）、类型、时间、大小搜。范围默认所有授权根。"""
    bases = [fs_edit.resolve(scope, must_exist=True)] if (scope or "").strip() else fs_edit.roots()
    kw = (q or "").strip().lower()
    use_glob = any(ch in kw for ch in "*?")
    import fnmatch
    t0 = time.time()
    hits, scanned = [], 0
    cutoff = (time.time() - days * 86400) if days else 0
    exts = set()
    if kind:
        for k, v in KIND.items():
            if k == kind or k.startswith(kind):
                exts |= v
    stop = False
    for base in bases:
        for root, dnames, fnames in os.walk(str(base)):
            if stop:
                break
            dnames[:] = [d for d in dnames if d not in (".git", "__pycache__", "node_modules")]
            for name in list(dnames) + fnames:
                scanned += 1
                if time.time() - t0 > budget_s or len(hits) >= limit:
                    stop = True
                    break
                p = Path(root) / name
                is_dir = name in dnames
                hay = name.lower()
                if kw and not (fnmatch.fnmatch(hay, kw) if use_glob else kw in hay):
                    continue
                if exts and (is_dir or p.suffix.lower() not in exts):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if cutoff and st.st_mtime < cutoff:
                    continue
                if min_size and (is_dir or st.st_size < min_size):
                    continue
                hits.append({"name": name, "path": str(p), "dir": is_dir,
                             "size": 0 if is_dir else st.st_size,
                             "size_text": "—" if is_dir else _fmt_size(st.st_size),
                             "mtime": int(st.st_mtime), "mtime_text": _ts(st.st_mtime),
                             "kind": kind_of(name, is_dir),
                             "rel": str(p.relative_to(base)) if _is_inside(p, base) else str(p)})
    hits.sort(key=lambda e: e["mtime"], reverse=True)
    return {"hits": hits[:limit], "scanned": scanned, "truncated": stop or len(hits) >= limit,
            "ms": int((time.time() - t0) * 1000), "bases": [str(b) for b in bases]}


def type_stats(scope: str = "", budget_s: float = 8.0) -> dict:
    bases = [fs_edit.resolve(scope, must_exist=True)] if (scope or "").strip() else fs_edit.roots()
    buckets: dict[str, dict] = {}
    t0 = time.time()
    total = 0
    files = 0
    for base in bases:
        for root, dnames, fnames in os.walk(str(base)):
            if time.time() - t0 > budget_s:
                break
            dnames[:] = [d for d in dnames if d not in (".git", "__pycache__", "node_modules")]
            for f in fnames:
                try:
                    st = (Path(root) / f).stat()
                except OSError:
                    continue
                k = kind_of(f)
                b = buckets.setdefault(k, {"kind": k, "bytes": 0, "files": 0})
                b["bytes"] += st.st_size
                b["files"] += 1
                total += st.st_size
                files += 1
    items = sorted(buckets.values(), key=lambda x: x["bytes"], reverse=True)
    for it in items:
        it["text"] = _fmt_size(it["bytes"])
        it["pct"] = round(it["bytes"] / total * 100, 1) if total else 0
    return {"items": items, "total": total, "total_text": _fmt_size(total), "files": files,
            "seconds": round(time.time() - t0, 1)}


# ---------------------------------------------------------------- 上传
def save_upload(dest_dir: str, filename: str, stream, actor: str = "file-manager") -> dict:
    """把浏览器拖上来的文件存进目录（同名自动加 (2)，不覆盖）。"""
    ddir = fs_edit.resolve(dest_dir, must_exist=True)
    if not ddir.is_dir():
        raise FsError("not_a_dir", f"不是目录：{ddir}")
    name = Path(filename or "upload.bin").name
    dst = _dedupe(fs_edit.resolve(str(ddir / name), must_exist=False))
    n = 0
    with open(str(dst), "wb") as out:
        while True:
            chunk = stream(1024 * 1024)
            if not chunk:
                break
            n += len(chunk)
            if n > MAX_UPLOAD_BYTES:
                out.close()
                dst.unlink(missing_ok=True)
                raise FsError("too_large", f"单个文件超过 {_fmt_size(MAX_UPLOAD_BYTES)}")
            out.write(chunk)
    fs_edit._record(str(dst), "upload", actor=actor, extra={"bytes_after": n})
    return {"ok": True, "path": str(dst), "name": dst.name, "size": n, "size_text": _fmt_size(n)}
