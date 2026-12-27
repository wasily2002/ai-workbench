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
import re
import time
from pathlib import Path

MAX_BYTES = 512 * 1024          # 单文件读取上限（超过只读前 512 KB 并提示）
BACKUP_DIR = Path.home() / ".ai-workbench" / "filebackup"
TRASH_DIR = Path.home() / ".ai-workbench" / "filedelete"


class FsError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


# R64：这些根等于把整台机器交出去，配置里写了也不认（宁可少一个目录，不可误伤系统盘）。
# 判定按「解析后的路径」做，`C:\`、`C:\Windows`、`C:\Users`、`/`、`/etc` 都在内。
DANGEROUS_ROOTS = [r"C:\\", r"C:\Windows", r"C:\Program Files", r"C:\Program Files (x86)",
                   r"C:\ProgramData", r"C:\Users", "/", "/etc", "/usr", "/bin", "/var", "/boot"]


def _is_dangerous(p: Path) -> bool:
    # R180：`C:\Users` 在危险名单里，连自己家的数据目录也一并被拒了——
    # 结果副驾的附件（~/.ai-workbench/ai_uploads）永远读不到，报「拒绝授权危险的根」。
    # 工作台自己的数据目录是明确的例外，先放行。
    try:
        sp = Path(p).resolve()
        for ex in (Path.home() / ".ai-workbench",):
            exr = ex.resolve()
            if sp == exr or exr in sp.parents:
                return False
    except OSError:
        pass
    s = str(p)
    for d in DANGEROUS_ROOTS:
        d = d.rstrip("\\/")
        if os.name == "nt":
            # C:\ 这种盘根：解析后就是 "C:\\"
            if len(s) <= len(d) + 2 and s.lower().rstrip("\\") == d.lower().rstrip("\\"):
                return True
            if d and (s.lower() == d.lower() or s.lower().startswith(d.lower() + "\\")):
                return True
        else:
            if s == d or (d != "" and s.startswith(d + "/")):
                return True
    return False


def roots() -> list[Path]:
    raw = os.getenv("WORKBENCH_FS_ROOTS", "")
    items = [p for p in raw.split(";" if os.name == "nt" else ":") if p.strip()]
    if not items:
        items = [r"D:\wasily-work", os.getcwd()]
        # R38：副驾的附件落在 ~/.ai-workbench/ai_uploads，得让它读得到
        up = Path(os.path.expanduser("~/.ai-workbench/ai_uploads"))
        if up.exists():
            items.append(str(up))
    out = []
    for p in items:
        try:
            rp = Path(p).expanduser().resolve()
        except OSError:
            continue
        if _is_dangerous(rp):
            # 不抛异常：配置写错不该让整个工作台起不来，但必须留痕，且这个根不生效
            print(f"[fs_edit] 拒绝授权危险的根：{rp}（整盘/系统目录不做可写根）", flush=True)
            continue
        out.append(rp)
    # 默认根会嵌套（D:/wasily-work 与 cwd 下的仓库），不收敛就会把同一个文件数两遍
    keep = []
    for r in sorted(out, key=lambda x: len(str(x))):
        if any(k == r or k in r.parents for k in keep):
            continue
        keep.append(r)
    return keep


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


PRUNE_DIRS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    "site-packages", ".cache", ".next", ".nuxt", "dist", "build", "target",
    "AppData", "Windows", "Program Files", "Program Files (x86)", "$Recycle.Bin",
    "System Volume Information", ".gradle", ".m2", ".idea", ".vscode",
    ".Trash", "Library", "Temp", "tmp",
}


_FIND_CACHE: dict = {}          # (q, roots) -> (expire_ts, hits)
_FIND_TTL = 60.0                # 命中过的结果缓存 1 分钟
_FIND_TTL_MISS = 10.0           # 空结果只缓存 10 秒：文件可能是刚建的


def find(name: str, limit: int = 40, budget_s: float = 2.5) -> list[dict]:
    """按文件名在授权根里找（R36）。用户嘴上说的是 `notes.md`，不是绝对路径。

    R61：全根 walk 之前要 0.9 s 以上，现在按「先宽后深、脏目录直接剪枝、超时收手」走，
    并且一旦凑够 limit 立刻返回——找文件是「够用就走」，不是全量盘点。

    R64：同一次会话里「读一下 notes.md」会被连问两三遍（槽位解析、找同名、再确认），
    每次都重走一遍目录树实在浪费。这里加一层 60 秒 TTL 缓存，空结果只缓存 10 秒
    （刚建的文件要能立刻被找到）。缓存键带 roots，配置一变就不复用了。
    """
    q = (name or "").strip().strip('"').strip("'")
    if not q or len(q) < 2:
        return []
    try:
        rk = tuple(str(r) for r in roots())
    except Exception:
        rk = ()
    ck = (q.lower(), limit, rk)
    now = time.monotonic()
    hit = _FIND_CACHE.get(ck)
    if hit and hit[0] > now:
        return [dict(x) for x in hit[1]]

    result = _find_walk(q, limit, budget_s)
    ttl = _FIND_TTL if result else _FIND_TTL_MISS
    if len(_FIND_CACHE) > 200:                    # 别让缓存无限长
        for k in [k for k, v in _FIND_CACHE.items() if v[0] <= now]:
            _FIND_CACHE.pop(k, None)
    _FIND_CACHE[ck] = (now + ttl, [dict(x) for x in result])
    return result


def _find_walk(q: str, limit: int, budget_s: float) -> list[dict]:
    hits = []
    low = q.lower()
    deadline = time.monotonic() + budget_s
    for root in roots():
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                (d for d in dirnames if d not in PRUNE_DIRS and not d.startswith(".")),
                key=len)
            for fn in filenames:
                if low in fn.lower():
                    p = Path(dirpath) / fn
                    try:
                        st = p.stat()
                    except OSError:
                        continue
                    sp = str(p)
                    if any(h["path"] == sp for h in hits):
                        continue
                    try:
                        rel = str(p.relative_to(root))
                    except ValueError:
                        rel = fn
                    hits.append({"name": fn, "path": sp, "rel": rel, "size": st.st_size,
                                 "exact": fn.lower() == low, "mtime": int(st.st_mtime)})
                    if len(hits) >= limit:
                        hits.sort(key=lambda x: (not x["exact"], -x["mtime"]))
                        return hits
            if time.monotonic() > deadline:
                break
    hits.sort(key=lambda x: (not x["exact"], -x["mtime"]))
    return hits


def resolve_lenient(path: str, must_exist: bool = True) -> Path:
    """先按原样解析；只是个文件名（没有分隔符）时，去授权根里找同名的那个。
    R36 之前「读一下 README.md」这种说法在副驾里永远执行不了，因为槽位只认盘符路径。
    """
    raw = (path or "").strip().strip('"').strip("'")
    if not raw:
        raise FsError("path_required")
    if re.match(r"^[A-Za-z]:", raw):
        return resolve(raw, must_exist=must_exist)
    if os.sep in raw or (os.altsep and os.altsep in raw):
        try:
            return resolve(raw, must_exist=must_exist)
        except FsError as e:
            # outside_roots 也是"这个相对路径猜错了"（相对路径按 cwd 拼出来的）
            if e.code not in ("not_found", "outside_roots") or not must_exist:
                raise
            # 模型常把相对路径写错（`docs/README.md`）：先按路径尾巴找，
            # 再退一步只按文件名找，别让一句"读一下 README.md"死在拼路径上。
            tail = raw.replace("\\", "/").lstrip("./").lower()
            # 解析路径必须看真实目录：缓存是给「对话里反复搜同一个词」用的，
            # 拿它来判歧义会漏掉刚新建的同名文件（R64 实测把 ambiguous 判丢了）。
            hits = [h for h in _find_walk(os.path.basename(raw), 40, 2.5)
                    if h["path"].replace("\\", "/").lower().endswith("/" + tail)]
            if hits:
                return resolve(hits[0]["path"], must_exist=must_exist)
            return resolve_lenient(os.path.basename(raw), must_exist=must_exist)
    hits = _find_walk(raw, 40, 2.5)
    exact = [h for h in hits if h["exact"]]
    cands = exact or hits
    if not cands:
        raise FsError("not_found", f"授权根里找不到 {raw}")
    # 同名多处时先按"离我近"排序：当前工作目录里的、层级浅的优先；
    # 只有名次打平（真的分不出该读哪一个）才报 ambiguous。
    cwd = Path(os.getcwd()).resolve()
    def _rank(h):
        p = Path(h["path"]).resolve()
        near = 0 if (cwd == p.parent or cwd in p.parents) else 1
        return (near, len(p.parts), -h["mtime"])
    cands = sorted(cands, key=_rank)
    if len(cands) > 1 and _rank(cands[0])[:2] == _rank(cands[1])[:2]:
        raise FsError("ambiguous", "同名文件不止一个：" + "；".join(h["path"] for h in cands[:4]))
    return resolve(cands[0]["path"], must_exist=must_exist)


def rename(path: str, new_name: str, actor: str = "workbench") -> dict:
    """重命名（同目录内）。目标已存在就拒绝，绝不静默覆盖。"""
    src = resolve(path, must_exist=True)
    if src.is_dir():
        raise FsError("is_a_dir", "目录暂不支持重命名")
    name = (new_name or "").strip().strip('"')
    if not name or any(ch in name for ch in '\\/:*?"<>|'):
        raise FsError("bad_name", f"名字不合法：{name!r}")
    dst = resolve(str(src.parent / name), must_exist=False)
    if dst.exists():
        raise FsError("exists", f"目标已存在：{dst.name}")
    src.rename(dst)
    _record(str(dst), "rename", actor=actor,
            extra={"bytes_before": src.stat().st_size if src.exists() else 0,
                   "from_path": str(src)})
    return {"path": str(dst), "from": str(src), "name": dst.name, "ok": True}


def move(path: str, dest_dir: str, actor: str = "workbench") -> dict:
    """移动/另存到另一个目录（目标目录必须在授权根内）。"""
    src = resolve(path, must_exist=True)
    dst_dir = resolve(dest_dir, must_exist=True)
    if not dst_dir.is_dir():
        raise FsError("not_a_dir", f"不是目录：{dst_dir}")
    dst = dst_dir / src.name
    if dst.exists():
        raise FsError("exists", f"目标已存在：{dst}")
    src.replace(dst)
    _record(str(dst), "move", actor=actor, extra={"from_path": str(src)})
    return {"path": str(dst), "from": str(src), "ok": True}


def delete(path: str, actor: str = "workbench") -> dict:
    """删除 = 移进本地回收站（`~/.ai-workbench/filedelete/`），可用 restore 拿回来。
    真删不可逆，工作台里不给这个按钮。"""
    src = resolve(path, must_exist=True)
    if src.is_dir():
        raise FsError("is_a_dir", "目录删除请在文件管理器里做")
    TRASH_DIR.mkdir(parents=True, exist_ok=True)
    raw = src.read_bytes()
    dest = TRASH_DIR / f"{int(time.time())}_{digest_bytes(raw)}_{src.name}"
    src.replace(dest)
    eid = _record(str(src), "delete", actor=actor, backup=str(dest),
                  extra={"bytes_before": len(raw)})
    return {"ok": True, "path": str(src), "trash": str(dest), "edit_id": eid}


def restore(edit_id: int, actor: str = "workbench") -> dict:
    """把 delete 掉的文件放回原位（目标存在就拒绝，不覆盖别人）。"""
    from app.db import get_conn
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM file_edits WHERE id=?", (edit_id,)).fetchone()
    if not row or row["action"] != "delete" or not row["backup_path"]:
        raise FsError("not_restorable", "这条记录不是可恢复的删除")
    trash = Path(row["backup_path"])
    if not trash.exists():
        raise FsError("not_found", f"回收站里已经没有：{trash.name}")
    dst = resolve(row["path"], must_exist=False)
    if dst.exists():
        raise FsError("exists", f"原位置已经有同名文件：{dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    trash.replace(dst)
    _record(str(dst), "restore", actor=actor, extra={"from_path": str(trash)})
    return {"ok": True, "path": str(dst)}


def _record(path: str, action: str, actor: str = "workbench", backup: str | None = None,
            extra: dict | None = None) -> int:
    from app.db import get_conn
    ex = extra or {}
    with get_conn() as conn:
        eid = conn.execute(
            "INSERT INTO file_edits(path, action, bytes_before, bytes_after, backup_path, actor) "
            "VALUES (?,?,?,?,?,?)",
            (path, action, ex.get("bytes_before", 0), ex.get("bytes_after", 0), backup, actor)).lastrowid
        conn.commit()
    return int(eid)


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
