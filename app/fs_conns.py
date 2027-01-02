"""R249：远程位置（FTP / SFTP / WebDAV）——「服务器文件管理」那套导入方式。

用户口径：**导入像 FTP 工具那样连过去拉，但页面就是 Windows 文件管理器；不要改变原始文件位置。**
所以这里的每个函数都只做两件事：**列远程**、**把远程复制一份到本地你指定的目录**。
远程那边一个都不删、不改、不移动；本地原有文件也不受影响（同名自动加 (2)）。

依赖说明（诚实）：
- FTP / FTPS：Python 标准库 `ftplib`，一定有。
- WebDAV：标准库 `urllib` 发 `PROPFIND` / `GET`，一定有。**只支持 https/http 的 WebDAV**。
- SFTP：需要 `paramiko`。当前环境**没装**，所以选 sftp 会明确告诉你「未安装 paramiko」，
  而不是假装连上了。要装就 `pip install paramiko`，装完这里自动可用（代码已写好）。
"""
from __future__ import annotations

import ftplib
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from app import fs_edit
from app.fs_edit import FsError

MAX_PULL_FILES = 800
MAX_PULL_BYTES = 2 * 1024 * 1024 * 1024        # 单次导入 2 GB 上限，防止一不小心拉一个盘


# ---------------------------------------------------------------- 存取
def _enc(s: str) -> str:
    from app.mail_api import _enc as enc
    return enc(s or "")


def _dec(s: str) -> str:
    from app.mail_api import _dec as dec
    return dec(s or "")


def _row(cid: int):
    from app.db import get_conn
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM fs_conns WHERE id=?", (int(cid),)).fetchone()
    if not r:
        raise FsError("not_found", "没有这个远程位置")
    return dict(r)


def cols() -> dict:
    return {"proto": {"ftp": "FTP", "sftp": "SFTP", "webdav": "WebDAV（https）"},
            "default_ports": {"ftp": 21, "sftp": 22, "webdav": 443},
            "sftp_ready": _sftp_ready()}


def _sftp_ready() -> bool:
    try:
        import paramiko  # noqa: F401
        return True
    except Exception:
        return False


def list_conns() -> dict:
    from app.db import get_conn
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT id,name,proto,host,port,username,root_path,tls,passive,note,created_at,
                      last_ok_at,last_error,length(secret_enc) AS seclen
               FROM fs_conns ORDER BY id""").fetchall()]
    for r in rows:
        r["secret_set"] = bool(r.pop("seclen", 0))
        r["ready"] = True if r["proto"] != "sftp" else _sftp_ready()
    return {"items": rows, **cols()}


def save_conn(body: dict) -> dict:
    from app.db import get_conn
    proto = (body.get("proto") or "ftp").lower()
    if proto not in ("ftp", "sftp", "webdav"):
        raise FsError("bad_proto", "只支持 ftp / sftp / webdav")
    host = (body.get("host") or "").strip()
    if not host:
        raise FsError("bad_host", "地址不能为空")
    port = int(body.get("port") or {"ftp": 21, "sftp": 22, "webdav": 443}[proto])
    name = (body.get("name") or host).strip()[:60]
    root = (body.get("root_path") or ("/" if proto != "webdav" else "/")).strip() or "/"
    tls = 1 if body.get("tls") else 0
    passive = 1 if body.get("passive", True) else 0
    note = (body.get("note") or "").strip()[:200]
    secret = body.get("secret")
    with get_conn() as conn:
        cid = body.get("id")
        if cid:
            cur = conn.execute(
                """UPDATE fs_conns SET name=?,proto=?,host=?,port=?,username=?,root_path=?,tls=?,
                     passive=?,note=?,last_error='' WHERE id=?""",
                (name, proto, host, port, (body.get("username") or "").strip(), root, tls,
                 passive, note, int(cid)))
            if not cur.rowcount:
                raise FsError("not_found", "没有这个远程位置")
            if secret:
                conn.execute("UPDATE fs_conns SET secret_enc=? WHERE id=?", (_enc(secret), int(cid)))
            cid = int(cid)
        else:
            cid = conn.execute(
                """INSERT INTO fs_conns(name,proto,host,port,username,secret_enc,root_path,tls,
                     passive,note) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (name, proto, host, port, (body.get("username") or "").strip(), _enc(secret or ""),
                 root, tls, passive, note)).lastrowid
        conn.commit()
    return {"ok": True, "id": cid}


def del_conn(cid: int) -> dict:
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("DELETE FROM fs_conns WHERE id=?", (int(cid),))
        conn.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 连接
def _ftp(c, timeout: int = 20):
    host, port = c["host"], int(c["port"] or 21)
    f = ftplib.FTP_TLS() if c["tls"] else ftplib.FTP()
    f.connect(host, port, timeout=timeout)
    if c["tls"]:
        f.login(c["username"] or "anonymous", _dec(c["secret_enc"]))
        f.prot_p()
    else:
        f.login(c["username"] or "anonymous", _dec(c["secret_enc"]))
    f.set_pasv(bool(c["passive"]))
    f.encoding = "utf-8"
    try:
        f.voidcmd("TYPE I")      # 二进制 + 允许 SIZE（ASCII 模式下多数服务器拒 SIZE）
    except Exception:
        pass
    return f


def _sftp(c, timeout: int = 20):
    if not _sftp_ready():
        raise FsError("sftp_unavailable", "没装 paramiko，装完就能用：pip install paramiko")
    import paramiko
    t = paramiko.Transport((c["host"], int(c["port"] or 22)))
    t.banner_timeout = timeout
    t.connect(username=c["username"], password=_dec(c["secret_enc"]))
    return paramiko.SFTPClient.from_transport(t)


def _dav_url(c, path: str) -> str:
    scheme = "https" if c["tls"] else "http"
    base = f"{scheme}://{c['host']}:{int(c['port'] or 443)}"
    root = (c["root_path"] or "/").rstrip("/")
    rel = (path or "/").lstrip("/")
    return base + root + ("/" + rel if rel else "/")


def _dav_req(c, method: str, path: str, body: bytes | None = None, depth: str = "1",
             timeout: int = 25) -> tuple[int, bytes]:
    import base64
    url = _dav_url(c, path)
    req = urllib.request.Request(url, data=body, method=method)
    token = base64.b64encode(f"{c['username']}:{_dec(c['secret_enc'])}".encode()).decode()
    req.add_header("Authorization", "Basic " + token)
    req.add_header("Depth", depth)
    if body is not None:
        req.add_header("Content-Type", "application/xml; charset=utf-8")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        raise FsError("conn_failed", f"{type(e).__name__}: {e}")


DAV_NS = "{DAV:}"


def _dav_list(c, path: str) -> list[dict]:
    body = (b'<?xml version="1.0" encoding="utf-8"?>'
            b'<d:propfind xmlns:d="DAV:"><d:prop><d:displayname/><d:getcontentlength/>'
            b'<d:getlastmodified/><d:resourcetype/></d:prop></d:propfind>')
    code, raw = _dav_req(c, "PROPFIND", path, body, depth="1")
    if code not in (200, 207):
        raise FsError("conn_failed", f"WebDAV 返回 {code}（401 多半是账号密码不对）")
    base_url = _dav_url(c, path)
    rootp = (c["root_path"] or "/").rstrip("/")
    out = []
    try:
        tree = ET.fromstring(raw)
    except ET.ParseError as e:
        raise FsError("conn_failed", f"WebDAV 回了无法解析的内容：{e}")
    for resp in tree.iter(DAV_NS + "response"):
        href = (resp.findtext(DAV_NS + "href") or "").strip()
        if not href:
            continue
        full = urllib.parse.urljoin(base_url, href)
        full_path = urllib.parse.unquote(urllib.parse.urlparse(full).path)
        if full_path.rstrip("/") == urllib.parse.unquote(
                urllib.parse.urlparse(base_url).path).rstrip("/"):
            continue          # 父目录自己
        name = full_path.rstrip("/").split("/")[-1]
        is_dir = resp.find(f"{DAV_NS}resourcetype/{DAV_NS}collection") is not None
        size = int(resp.findtext(DAV_NS + "getcontentlength") or 0)
        lm = resp.findtext(DAV_NS + "getlastmodified") or ""
        rel = full_path[len(rootp):] if (rootp and full_path.startswith(rootp)) else full_path
        out.append({"name": name, "path": rel or "/", "dir": is_dir, "size": size,
                    "mtime_text": lm[:25], "kind": ""})
    return out


# ---------------------------------------------------------------- 浏览
def remote_list(cid: int, path: str = "") -> dict:
    c = _row(cid)
    proto = c["proto"]
    p = path or c["root_path"] or "/"
    entries: list[dict] = []
    if proto == "ftp":
        f = _ftp(c)
        try:
            f.cwd(p)
            listing = None
            try:
                listing = list(f.mlsd())
            except Exception:
                listing = None
            if listing is not None:
                for name, facts in listing:
                    if name in (".", ".."):
                        continue
                    is_dir = (facts.get("type") or "").lower() == "dir"
                    entries.append({"name": name,
                                    "path": (p.rstrip("/") + "/" + name) if p != "/" else "/" + name,
                                    "dir": is_dir,
                                    "size": 0 if is_dir else int(facts.get("size") or 0),
                                    "mtime_text": (facts.get("modify") or "")[:4] + "-"
                                                  + (facts.get("modify") or "")[4:6] + "-"
                                                  + (facts.get("modify") or "")[6:8],
                                    "kind": ""})
            else:
                for n in f.nlst():
                    base = n.split("/")[-1]
                    if base in (".", ".."):
                        continue
                    is_dir = False
                    size = 0
                    try:
                        f.cwd(n)
                        f.cwd(p)
                        is_dir = True
                    except ftplib.error_perm:
                        try:
                            size = f.size(n) or 0
                        except Exception:
                            size = 0
                    entries.append({"name": base, "path": (p.rstrip("/") + "/" + base) if p != "/"
                                    else "/" + base, "dir": is_dir, "size": size,
                                    "kind": ""})
        finally:
            try:
                f.quit()
            except Exception:
                pass
    elif proto == "sftp":
        s = _sftp(c)
        try:
            for a in s.listdir_attr(p):
                entries.append({"name": a.filename,
                                "path": (p.rstrip("/") + "/" + a.filename),
                                "dir": bool(a.st_mode and (a.st_mode & 0o040000)),
                                "size": a.st_size or 0, "kind": ""})
        finally:
            try:
                s.close()
            except Exception:
                pass
    else:
        entries = _dav_list(c, p)
    for e in entries:
        e["size_text"] = _fmt(e["size"]) if not e["dir"] else "—"
    return {"ok": True, "path": p, "entries": entries, "proto": proto,
            "root_path": c["root_path"], "name": c["name"]}


def test_conn(cid: int) -> dict:
    c = _row(cid)
    t0 = time.time()
    try:
        r = remote_list(cid, c["root_path"] or "/")
        n = len(r["entries"])
        _mark(cid, ok=True)
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "entries": n,
                "proto": c["proto"]}
    except Exception as e:
        msg = str(e) if isinstance(e, FsError) else f"{type(e).__name__}: {e}"
        _mark(cid, ok=False, err=msg)
        return {"ok": False, "error": msg, "proto": c["proto"]}


def _mark(cid: int, ok: bool, err: str = "") -> None:
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("UPDATE fs_conns SET last_ok_at=?, last_error=? WHERE id=?",
                     (datetime.now().isoformat(timespec="seconds") if ok else None, err, int(cid)))
        conn.commit()


# ---------------------------------------------------------------- 导入（复制到本地）
def pull(cid: int, remote_paths: list[str], local_dir: str, actor: str = "file-manager",
         recurse: bool = True) -> dict:
    """把远程条目**复制**到本地目录。远程不动、本地同名加 (2)。"""
    from app import files_manage
    c = _row(cid)
    ddir = fs_edit.resolve(local_dir, must_exist=True)
    if not ddir.is_dir():
        raise FsError("not_a_dir", f"不是目录：{ddir}")
    got, failed = [], []
    budget = {"files": 0, "bytes": 0}

    def take(name: str, size: int, reader, target_dir: Path):
        if budget["files"] >= MAX_PULL_FILES:
            raise FsError("too_many", f"一次最多导入 {MAX_PULL_FILES} 个文件，请分批")
        if budget["bytes"] + size > MAX_PULL_BYTES:
            raise FsError("too_big", "这次会超过 2 GB，请分批导入")
        dst = files_manage._dedupe(fs_edit.resolve(str(target_dir / name), must_exist=False))
        with open(str(dst), "wb") as out:
            reader(out)
        budget["files"] += 1
        budget["bytes"] += dst.stat().st_size
        fs_edit._record(str(dst), "import", actor=actor,
                        extra={"bytes_after": dst.stat().st_size,
                               "from_path": f"{c['proto']}://{c['host']}{''}"})
        got.append({"remote": name, "local": str(dst), "size": dst.stat().st_size})

    proto = c["proto"]
    if proto == "ftp":
        f = _ftp(c)

        def is_dir(path: str) -> bool:
            cur = f.pwd()
            try:
                f.cwd(path)
                return True
            except ftplib.error_perm:
                return False
            finally:
                try:
                    f.cwd(cur)
                except Exception:
                    pass

        def walk(rpath: str, ldir: Path):
            ldir.mkdir(parents=True, exist_ok=True)
            cur = f.pwd()
            f.cwd(rpath)
            names = f.nlst()
            f.cwd(cur)
            for n in names:
                base = n.split("/")[-1]
                if base in (".", ".."):
                    continue
                child = (rpath.rstrip("/") + "/" + base) if rpath != "/" else "/" + base
                if is_dir(child):
                    if recurse:
                        walk(child, ldir / base)
                    else:
                        failed.append({"path": child, "error": "这是目录（没开递归）"})
                else:
                    try:
                        size = f.size(child) or 0
                    except Exception:
                        size = 0
                    take(base, size,
                         lambda out, cp=child: f.retrbinary("RETR " + cp, out.write), ldir)

        try:
            for rp in remote_paths:
                try:
                    base = rp.rstrip("/").split("/")[-1] or "root"
                    if is_dir(rp):
                        sub = ddir / base
                        i, cand = 2, sub
                        while cand.exists():
                            cand = ddir / f"{base} ({i})"
                            i += 1
                        walk(rp, cand)
                    else:
                        try:
                            size = f.size(rp) or 0
                        except Exception:
                            size = 0
                        take(base, size,
                             lambda out, cp=rp: f.retrbinary("RETR " + cp, out.write), ddir)
                except FsError as e:
                    failed.append({"path": rp, "error": e.message})
                except Exception as e:
                    failed.append({"path": rp, "error": f"{type(e).__name__}: {e}"})
        finally:
            try:
                f.quit()
            except Exception:
                pass
    elif proto == "webdav":
        for rp in remote_paths:
            try:
                name = rp.rstrip("/").split("/")[-1]
                code, raw = _dav_req(c, "GET", rp)
                if code != 200:
                    failed.append({"path": rp, "error": f"WebDAV GET {code}"})
                    continue
                take(name, len(raw), lambda out, b=raw: out.write(b), ddir)
            except FsError as e:
                failed.append({"path": rp, "error": e.message})
            except Exception as e:
                failed.append({"path": rp, "error": f"{type(e).__name__}: {e}"})
    else:
        s = _sftp(c)
        try:
            def puts(rpath: str, out):
                with s.open(rpath, "rb") as rf:
                    while True:
                        b = rf.read(1024 * 512)
                        if not b:
                            break
                        out.write(b)

            for rp in remote_paths:
                try:
                    stt = s.stat(rp)
                    if stt.st_mode & 0o040000:
                        if not recurse:
                            failed.append({"path": rp, "error": "这是目录（没开递归）"})
                            continue
                        base = rp.rstrip("/").split("/")[-1]
                        sub = ddir / base
                        sub.mkdir(parents=True, exist_ok=True)
                        for a in s.listdir_attr(rp):
                            if a.st_mode & 0o040000:
                                failed.append({"path": rp + "/" + a.filename,
                                               "error": "SFTP 暂不递归子目录"})
                            else:
                                take(a.filename, a.st_size or 0,
                                     lambda out, cp=rp + "/" + a.filename: puts(cp, out), sub)
                    else:
                        take(rp.rstrip("/").split("/")[-1], stt.st_size or 0,
                             lambda out, cp=rp: puts(cp, out), ddir)
                except FsError as e:
                    failed.append({"path": rp, "error": e.message})
                except Exception as e:
                    failed.append({"path": rp, "error": f"{type(e).__name__}: {e}"})
        finally:
            try:
                s.close()
            except Exception:
                pass
    return {"ok": not failed, "imported": got, "failed": failed,
            "files": budget["files"], "bytes": budget["bytes"],
            "bytes_text": _fmt(budget["bytes"]), "local_dir": str(ddir)}


def _fmt(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return (f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}")
        n /= 1024.0
    return f"{n:.1f} TB"
