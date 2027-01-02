# -*- coding: utf-8 -*-
"""邮件客户端补齐（R250）：把「邮件」页做到 Foxmail 日常可用所需要的那些件。

这一层只放「收发之外、客户端内」的小能力，全部本地、可逆、不碰网络：
- 签名：多份 + 默认一份，写信时自动带（`mail_signatures`，迁移 122）
- 收件人补全：通讯录 + 历史收发地址一起按用得多少排序，边打边给
- 把发件人一键存进通讯录
- 附件预览（inline 打开）与「存到文件」——落盘复用 R249 的文件管理器根目录与重名规则
- 邮件头详情：给「看起来像钓鱼」的信一个查证入口（发件地址、Message-ID、服务器 uid、投递时间）
- 垃圾箱还原 / 清空（彻底删除仍走 `mail_workbench.purge`，附件一并清）
"""
from __future__ import annotations

import base64
import os
import shutil
from pathlib import Path

from app.db import get_conn

MAX_SIG_BYTES = 200 * 1024
HOME = Path(os.path.expanduser(os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench")))


# ---------------------------------------------------------------- 签名
def _sig_row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "html": r["html"] or "",
            "is_default": bool(r["is_default"]), "created_at": r["created_at"]}


def sig_list() -> dict:
    with get_conn() as c:
        rows = [_sig_row(r) for r in c.execute(
            "SELECT * FROM mail_signatures ORDER BY is_default DESC, id").fetchall()]
    return {"items": rows, "default": next((x for x in rows if x["is_default"]), None)}


def sig_save(body: dict) -> dict:
    name = (body.get("name") or "").strip()
    html = body.get("html") or ""
    if not name:
        return {"ok": False, "error": "name_required"}
    if len(html.encode("utf-8")) > MAX_SIG_BYTES:
        return {"ok": False, "error": "too_large", "limit": MAX_SIG_BYTES}
    sid = int(body.get("id") or 0)
    make_default = bool(body.get("is_default"))
    with get_conn() as c:
        if sid:
            r = c.execute("SELECT id FROM mail_signatures WHERE id=?", (sid,)).fetchone()
            if not r:
                return {"ok": False, "error": "not_found"}
            c.execute("UPDATE mail_signatures SET name=?, html=? WHERE id=?", (name, html, sid))
        else:
            cur = c.execute("INSERT INTO mail_signatures(name, html) VALUES (?,?)", (name, html))
            sid = cur.lastrowid
        if make_default:
            c.execute("UPDATE mail_signatures SET is_default=0")
            c.execute("UPDATE mail_signatures SET is_default=1 WHERE id=?", (sid,))
        c.commit()
    return {"ok": True, "id": sid}


def sig_del(sid: int) -> dict:
    with get_conn() as c:
        r = c.execute("SELECT is_default FROM mail_signatures WHERE id=?", (sid,)).fetchone()
        if not r:
            return {"ok": False, "error": "not_found"}
        c.execute("DELETE FROM mail_signatures WHERE id=?", (sid,))
        # 删的是默认签名时，把剩下最新的一份顶上去，免得下次写信静默没签名
        if r["is_default"]:
            nxt = c.execute("SELECT id FROM mail_signatures ORDER BY id DESC LIMIT 1").fetchone()
            if nxt:
                c.execute("UPDATE mail_signatures SET is_default=1 WHERE id=?", (nxt["id"],))
        c.commit()
    return {"ok": True}


def sig_default() -> dict:
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_signatures WHERE is_default=1 LIMIT 1").fetchone()
    return {"ok": True, "signature": _sig_row(r) if r else None}


# ---------------------------------------------------------------- 收件人补全
def suggest(q: str = "", limit: int = 8) -> dict:
    """通讯录在前、历史来往在后；同一地址只出现一次，按「用得多」排。

    历史地址从本地邮件库里数，不改任何邮件；没有任何来往时就是空的。
    """
    q = (q or "").strip().lower()
    limit = max(1, min(20, int(limit or 8)))
    out, seen = [], set()

    def push(email, name, kind, hits=0):
        key = (email or "").lower().strip()
        if not key or key in seen or "@" not in key:
            return
        seen.add(key)
        out.append({"email": email.strip(), "name": name or "", "kind": kind, "hits": hits})

    with get_conn() as c:
        if q:
            rows = c.execute(
                "SELECT email,name FROM mail_contacts WHERE lower(email) LIKE ? OR lower(name) LIKE ? "
                "ORDER BY is_friend DESC, id", ("%" + q + "%", "%" + q + "%")).fetchall()
        else:
            rows = c.execute("SELECT email,name FROM mail_contacts ORDER BY is_friend DESC, id "
                             "LIMIT 50").fetchall()
        for r in rows:
            push(r["email"], r["name"], "contact")

        # 历史：把 from_addr / to_addrs 拆开数频次（只数最近 2000 封，别把库拖死）
        like = "%" + q + "%"
        rows = c.execute(
            """SELECT from_addr, from_name, to_addrs FROM mail_msgs
               WHERE folder_key<>'trash' AND (lower(from_addr) LIKE ? OR lower(to_addrs) LIKE ?)
               ORDER BY sent_at DESC LIMIT 2000""", (like, like)).fetchall()
        freq = {}
        names = {}
        for r in rows:
            frm = (r["from_addr"] or "").strip()
            if frm:
                freq[frm.lower()] = freq.get(frm.lower(), 0) + 1
                if r["from_name"]:
                    names.setdefault(frm.lower(), r["from_name"])
            for addr in (r["to_addrs"] or "").replace(";", ",").split(","):
                a = _addr_only(addr)
                if a:
                    freq[a.lower()] = freq.get(a.lower(), 0) + 1
        for addr, n in sorted(freq.items(), key=lambda kv: -kv[1]):
            if q and q not in addr:
                continue
            push(addr, names.get(addr, ""), "history", n)
            if len(out) >= limit:
                break
    return {"ok": True, "items": out[:limit]}


def _addr_only(s: str) -> str:
    s = (s or "").strip()
    if "<" in s and ">" in s:
        s = s[s.index("<") + 1:s.index(">")]
    return s.strip().strip('"').strip()


def contact_add(email: str, name: str = "") -> dict:
    email = _addr_only(email)
    if "@" not in email:
        return {"ok": False, "error": "bad_email"}
    with get_conn() as c:
        r = c.execute("SELECT id,name FROM mail_contacts WHERE lower(email)=lower(?)",
                      (email,)).fetchone()
        if r:
            if name and not (r["name"] or "").strip():
                c.execute("UPDATE mail_contacts SET name=? WHERE id=?", (name.strip(), r["id"]))
                c.commit()
            return {"ok": True, "id": r["id"], "existed": True}
        cur = c.execute("INSERT INTO mail_contacts(email,name) VALUES (?,?)",
                        (email, (name or "").strip()))
        c.commit()
    return {"ok": True, "id": cur.lastrowid, "existed": False}


# ---------------------------------------------------------------- 附件：预览 / 存到文件
def _rebased(p: Path, msg_id: int) -> Path | None:
    """库里的附件路径是**绝对路径**，工作目录一搬（R257 从 C 盘搬到 D 盘）就全指向老家。
    文件确实还在、只是前缀过期时，按 `<工作目录>/mail_atts/<msg_id>/<文件名>` 找回来。"""
    cand = HOME / "mail_atts" / str(msg_id) / p.name
    return cand if cand.exists() else None


def repair_att_paths() -> int:
    """把 mail_atts.path 里过期的绝对前缀改写成当前工作目录（幂等，只改真的找得到的）。"""
    n = 0
    with get_conn() as c:
        rows = c.execute("SELECT id, msg_id, path FROM mail_atts").fetchall()
        for r in rows:
            p = Path(r["path"] or "")
            if not r["path"] or p.exists():
                continue
            fixed = _rebased(p, int(r["msg_id"]))
            if not fixed:
                continue
            c.execute("UPDATE mail_atts SET path=? WHERE id=?", (str(fixed), r["id"]))
            n += 1
        c.commit()
    return n


def att_path(att_id: int) -> tuple[Path | None, dict]:
    with get_conn() as c:
        a = c.execute("SELECT * FROM mail_atts WHERE id=?", (att_id,)).fetchone()
    if not a:
        return None, {"error": "not_found"}
    p = Path(a["path"] or "")
    if p.exists():
        return p, dict(a)
    fixed = _rebased(p, int(a["msg_id"])) if a["path"] else None
    if fixed:
        # 顺手把库里的路径改对，下次不用再找一遍
        try:
            with get_conn() as c:
                c.execute("UPDATE mail_atts SET path=? WHERE id=?", (str(fixed), att_id))
                c.commit()
        except Exception:
            pass
        d = dict(a)
        d["path"] = str(fixed)
        return fixed, d
    return None, {"error": "file_gone", "hint": "附件文件不在了，对这封邮件「补拉附件」再试"}


def save_att(att_id: int, dest_dir: str) -> dict:
    """把附件存进文件管理器的某个授权根目录里（重名加 (2)，原邮件不动）。"""
    from app import files_manage as FM
    from app import fs_edit

    p, a = att_path(att_id)
    if not p:
        return {"ok": False, **a}
    try:
        ddir = fs_edit.resolve(dest_dir, must_exist=True)
    except Exception as e:
        return {"ok": False, "error": "bad_dest", "detail": str(e)}
    if not ddir.is_dir():
        return {"ok": False, "error": "not_a_dir"}
    name = Path(a["filename"] or "attachment.bin").name
    try:
        dst = FM._dedupe(fs_edit.resolve(str(ddir / name), must_exist=False))
    except Exception as e:
        return {"ok": False, "error": "bad_dest", "detail": str(e)}
    shutil.copyfile(str(p), str(dst))
    try:
        fs_edit._record(str(dst), "mail_att_save", actor="mail",
                        extra={"att_id": att_id, "bytes_written": dst.stat().st_size})
    except Exception:
        pass
    return {"ok": True, "path": str(dst), "name": dst.name,
            "size_text": FM._fmt_size(dst.stat().st_size)}


# ---------------------------------------------------------------- 邮件头 / 垃圾箱
def headers(msg_id: int) -> dict:
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_msgs WHERE id=?", (msg_id,)).fetchone()
        acc = None
        if r:
            acc = c.execute("SELECT email,label,imap_host FROM mail_accounts WHERE id=?",
                            (r["account_id"],)).fetchone()
    if not r:
        return {"ok": False, "error": "not_found"}
    d = dict(r)
    return {"ok": True, "items": [
        {"k": "发件人", "v": (d.get("from_name") or "") + " <" + (d.get("from_addr") or "") + ">"},
        {"k": "收件人", "v": d.get("to_addrs") or ""},
        {"k": "主题", "v": d.get("subject") or "(无主题)"},
        {"k": "时间", "v": (d.get("sent_at") or "").replace("T", " ")},
        {"k": "Message-ID", "v": d.get("msgid") or "(没有，本地生成或对方未给)"},
        {"k": "会话 ID", "v": d.get("thread_id") or "(单封)"},
        {"k": "服务器 UID", "v": str(d.get("uid") or "(本地导入)")},
        {"k": "所在账号", "v": ((acc["label"] or "") + " <" + (acc["email"] or "") + ">")
         if acc else "(账号已删)"},
        {"k": "本地文件夹", "v": d.get("folder_key") or ""},
        {"k": "大小", "v": ("%s 字节" % d["size"]) if d.get("size") else "(未记录)"},
        {"k": "入库时间", "v": (d.get("fetched_at") or "").replace("T", " ")},
        {"k": "带入回收站", "v": (d.get("deleted_at") or "").replace("T", " ") or "否"},
    ]}


def restore(ids: list[int]) -> dict:
    ids = [int(x) for x in (ids or [])]
    if not ids:
        return {"ok": False, "error": "no_ids"}
    ph = ",".join("?" * len(ids))
    with get_conn() as c:
        n = c.execute(f"UPDATE mail_msgs SET folder_key='inbox', deleted_at=NULL "
                      f"WHERE id IN ({ph}) AND folder_key='trash'", list(ids)).rowcount
        c.commit()
    return {"ok": True, "restored": n or 0}


def trash_all() -> list[int]:
    with get_conn() as c:
        return [r["id"] for r in c.execute(
            "SELECT id FROM mail_msgs WHERE folder_key='trash'").fetchall()]


def empty_trash() -> dict:
    """清空垃圾箱 = 对箱内每一封走 purge（附件一起清，不留孤文件）。"""
    from app.mail_workbench import purge
    ids = trash_all()
    if not ids:
        return {"ok": True, "purged": 0}
    total = 0
    for i in range(0, len(ids), 200):
        chunk = ids[i:i + 200]
        r = purge(chunk)
        total += int(r.get("purged") or 0)
    return {"ok": True, "purged": total}


def b64_of(path: str) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    return base64.b64encode(p.read_bytes()).decode("ascii")
