"""工作台的本机文件编辑（R27）：「在工作台里编辑本机所有文件」这条诉求的落地点。

三条硬约束，全部在代码里强制的，不靠自觉：
1. **只允许在授权根目录里写**：根目录来自 `WORKBENCH_FS_ROOTS`（`;` 分隔），默认 `D:\\wasily-work`
   与工作台自己的 agent 工作区。`..` 穿越、符号链接绕道、根外绝对路径一律拒绝（用 resolve 后比较）。
2. **覆盖前先备份**：每次写入把旧内容存到 `~/.ai-workbench/filebackup/`，并在 `file_edits` 里记一行
   （谁、哪个文件、改动前后字节数与摘要）。没有备份不算改过。
3. **乐观并发**：写入可以带 `expect_digest`（读出来时拿到的摘要）。文件在这期间被别人改过 → 409，
   绝不"后写覆盖先写"。

二进制文件（含 NUL 字节 / 解码失败）只读不改：编辑器不是十六进制工具，硬改会毁文件。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

MAX_BYTES = 512 * 1024          # 单文件读取上限（超过只读前 512 KB 并提示）
BACKUP_DIR = Path.home() / ".ai-workbench" / "filebackup"


class FsError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def roots() -> list[Path]:
    raw = os.getenv("WORKBENCH_FS_ROOTS", "")
    items = [p for p in raw.split(";" if os.name == "nt" else ":") if p.strip()]
    if not items:
        items = [r"D:\wasily-work", os.getcwd()]
    out = []
    for p in items:
        try:
            out.append(Path(p).expanduser().resolve())
        except OSError:
            continue
    return out


def resolve(path: str, must_exist: bool = False) -> Path:
    """把用户给的路径变成绝对路径并校验在授权根内。"""
    if not path or not str(path).strip():
        raise FsError("path_required")
    p = Path(str(path).strip()).expanduser()
    try:
        p = p.resolve()
    except OSError as e:
        raise FsError("bad_path", str(e))
    for r in roots():
        if p == r or r in p.parents:
            if must_exist and not p.exists():
                raise FsError("not_found", f"不存在：{p}")
            return p
    raise FsError("outside_roots", f"不在授权根目录内：{p}")


def digest_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def _looks_binary(b: bytes) -> bool:
    if b"\x00" in b[:4096]:
        return True
    try:
        b.decode("utf-8")
        return False
    except UnicodeDecodeError:
        try:
            b.decode("gbk")
            return False
        except UnicodeDecodeError:
            return True


def list_dir(path: str) -> dict:
    p = resolve(path, must_exist=True)
    if not p.is_dir():
        raise FsError("not_a_dir", f"不是目录：{p}")
    entries = []
    for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
        try:
            st = child.stat()
        except OSError:
            continue
        entries.append({"name": child.name, "path": str(child), "dir": child.is_dir(),
                        "size": 0 if child.is_dir() else st.st_size,
                        "mtime": int(st.st_mtime), "ext": "" if child.is_dir() else child.suffix.lower()})
    return {"path": str(p), "parent": str(p.parent) if p != p.anchor else None,
            "entries": entries, "roots": [str(r) for r in roots()]}


def read_text(path: str) -> dict:
    p = resolve(path, must_exist=True)
    if p.is_dir():
        raise FsError("is_a_dir", "这是目录，不能当文件读")
    raw = p.read_bytes()
    truncated = len(raw) > MAX_BYTES
    body = raw[:MAX_BYTES]
    if _looks_binary(body):
        raise FsError("binary", f"二进制文件不支持编辑（{len(raw)} 字节）")
    try:
        text = body.decode("utf-8")
        enc = "utf-8"
    except UnicodeDecodeError:
        text = body.decode("gbk", errors="replace")
        enc = "gbk"
    return {"path": str(p), "text": text, "encoding": enc, "bytes": len(raw),
            "truncated": truncated, "digest": digest_bytes(raw),
            "mtime": int(p.stat().st_mtime), "editable": not truncated}


def _backup(p: Path, raw: bytes) -> str:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{int(time.time())}_{digest_bytes(raw)}_{p.name}"
    dest = BACKUP_DIR / name
    dest.write_bytes(raw)
    return str(dest)


def write_text(path: str, content: str, expect_digest: str | None = None,
               actor: str = "workbench") -> dict:
    """写入文本。带 expect_digest 时做乐观并发；覆盖前备份原文件。"""
    p = resolve(path, must_exist=False)
    if p.is_dir():
        raise FsError("is_a_dir", "这是目录")
    p.parent.mkdir(parents=True, exist_ok=True)
    old_raw = p.read_bytes() if p.exists() else b""
    old_digest = digest_bytes(old_raw) if p.exists() else None
    if expect_digest and old_digest and expect_digest != old_digest:
        raise FsError("digest_mismatch",
                      f"文件已变化（期望 {expect_digest}，实际 {old_digest}），请重新读取再改")
    if p.exists() and _looks_binary(old_raw[:4096]):
        raise FsError("binary", "拒绝覆盖二进制文件")
    backup = _backup(p, old_raw) if p.exists() else None
    data = content.encode("utf-8")
    p.write_bytes(data)
    new_digest = digest_bytes(data)
    from app.db import get_conn
    with get_conn() as conn:
        eid = conn.execute(
            "INSERT INTO file_edits(path, action, bytes_before, bytes_after, digest_before, "
            "digest_after, backup_path, actor) VALUES (?,?,?,?,?,?,?,?)",
            (str(p), "write" if old_raw else "create", len(old_raw), len(data),
             old_digest, new_digest, backup, actor)).lastrowid
        conn.commit()
    return {"path": str(p), "bytes": len(data), "digest": new_digest,
            "previous_digest": old_digest, "backup": backup, "edit_id": eid, "created": not old_raw}


def mkdir(path: str, actor: str = "workbench") -> dict:
    p = resolve(path, must_exist=False)
    p.mkdir(parents=True, exist_ok=True)
    with __import__("app.db", fromlist=["get_conn"]).get_conn() as conn:
        conn.execute("INSERT INTO file_edits(path, action, bytes_before, bytes_after, actor) "
                     "VALUES (?, 'mkdir', 0, 0, ?)", (str(p), actor))
        conn.commit()
    return {"path": str(p), "ok": True}


def history(path: str = "", limit: int = 50) -> list[dict]:
    from app.db import get_conn
    with get_conn() as conn:
        if path:
            p = resolve(path, must_exist=False)
            rows = conn.execute(
                "SELECT * FROM file_edits WHERE path=? ORDER BY id DESC LIMIT ?",
                (str(p), limit)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM file_edits ORDER BY id DESC LIMIT ?",
                                (limit,)).fetchall()
    return [dict(r) for r in rows]


def stats() -> dict:
    from app.db import get_conn
    with get_conn() as conn:
        n = conn.execute("SELECT COUNT(*) n FROM file_edits").fetchone()["n"]
        files = conn.execute("SELECT COUNT(DISTINCT path) n FROM file_edits").fetchone()["n"]
        bytes_ = conn.execute("SELECT COALESCE(SUM(bytes_after),0) n FROM file_edits").fetchone()["n"]
    return {"edits": n, "files_touched": files, "bytes_written": bytes_,
            "roots": [str(r) for r in roots()]}
