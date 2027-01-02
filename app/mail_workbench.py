# -*- coding: utf-8 -*-
"""邮件工作台内核（R240）：把「收件箱」补成 Foxmail 级的本地邮件管理。

`mail_api` 只负责「和服务器说话」（IMAP/POP3 拉信、SMTP 发信、正文清洗）。这里补的是
客户端那一半：本地文件夹体系、会话线程、已读/星标/标记、草稿、回复/转发引用、
规则过滤器、全文搜索、导入导出、未读汇总。

设计取舍：
- **系统文件夹是虚拟的**（收件箱/已发送/草稿/垃圾箱 + 星标/全部/带附件视图），只有自定义
  文件夹落库；这样「移动」永远只是改 `mail_msgs.folder_key`，不会出现两个真相。
- **全文搜索走 FTS5**（`mail_fts`），关键词命中主题/发件人/正文/附件名；无关键词时退回普通查询，
  排序始终 `sent_at DESC`，和 Foxmail 列表一致。
- **规则是「进信后跑一次」**：`rules_at` 记什么时候跑过，重复同步不会二次命中（幂等）。
- 不涉币、不涉评分，动作只允许：移到某文件夹、标星、标已读、丢垃圾箱 —— 都是可逆的本地操作。
"""
from __future__ import annotations

import base64
import email.utils
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.db import get_conn

# ---------------------------------------------------------------- 常量
SYS_FOLDERS = [
    ("inbox", "收件箱"),
    ("sent", "已发送"),
    ("drafts", "草稿"),
    ("trash", "垃圾箱"),
]
VIEWS = [
    ("starred", "星标"),
    ("att", "带附件"),
    ("all", "全部邮件"),
]
SYSTEM_KEYS = {k for k, _ in SYS_FOLDERS} | {k for k, _ in VIEWS}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_folders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER DEFAULT 0,
  slug TEXT,
  name TEXT,
  kind TEXT DEFAULT 'custom',
  sort INTEGER DEFAULT 100,
  created_at TEXT DEFAULT (datetime('now')),
  UNIQUE(account_id, slug));

CREATE TABLE IF NOT EXISTS mail_rules(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT, enabled INTEGER DEFAULT 1, account_id INTEGER DEFAULT 0,
  cond_json TEXT DEFAULT '{}', act_json TEXT DEFAULT '{}', stop INTEGER DEFAULT 0,
  hits INTEGER DEFAULT 0, last_run_at TEXT,
  created_at TEXT DEFAULT (datetime('now')));

CREATE VIRTUAL TABLE IF NOT EXISTS mail_fts USING fts5(
  msg_id UNINDEXED, subject, from_text, body, att_text, tokenize='unicode61');
"""

_NEW_COLS = [
    ("folder_key", "TEXT"),
    ("starred", "INTEGER DEFAULT 0"),
    ("thread_id", "TEXT"),
    ("draft_json", "TEXT"),
    ("in_reply_to", "TEXT"),
    ("refs", "TEXT"),
    ("deleted_at", "TEXT"),
    ("rules_at", "TEXT"),
    ("signature", "TEXT"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure():
    """建表 + 补列 + 回填 folder_key/thread_id + 灌 FTS。可重复调用。"""
    with get_conn() as c:
        for stmt in [s.strip() for s in _SCHEMA.split(";") if s.strip()]:
            c.execute(stmt)
        c.commit()
        has_msgs = bool(c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_msgs'").fetchone())
        if not has_msgs:
            return          # 先于 mail_api 被导入时，等它建完表再补（下次调用会做）
        for col, typ in _NEW_COLS:
            try:
                c.execute(f"ALTER TABLE mail_msgs ADD COLUMN {col} {typ}")
            except sqlite3.Error:
                pass
        c.execute("UPDATE mail_msgs SET folder_key=folder "
                  "WHERE folder_key IS NULL OR folder_key=''")
        c.commit()
        # 线程补齐（老邮件没有 thread_id）
        rows = c.execute("SELECT id,msgid,subject,sent_at,in_reply_to,refs FROM mail_msgs "
                         "WHERE thread_id IS NULL OR thread_id=''").fetchall()
        for r in rows:
            tid = _thread_for(c, {"msgid": r["msgid"], "subject": r["subject"],
                                  "sent_at": r["sent_at"], "in_reply_to": r["in_reply_to"],
                                  "refs": r["refs"], "id": r["id"]})
            c.execute("UPDATE mail_msgs SET thread_id=? WHERE id=?", (tid, r["id"]))
        # FTS 回填：只补没进索引的
        have = {x[0] for x in c.execute("SELECT msg_id FROM mail_fts").fetchall()}
        for r in c.execute("SELECT id FROM mail_msgs").fetchall():
            if r[0] not in have:
                index_msg(c, r[0])
        c.commit()


def _norm_subject(s: str) -> str:
    s = re.sub(r"(?i)^\s*((re|fw|fwd|回复|转发)\s*[:：]\s*)+", "", (s or "").strip())
    return re.sub(r"\s+", " ", s).strip().lower()


def _thread_for(c, row) -> str:
    """会话 id：优先认 References/In-Reply-To 里已经在库的根，否则自己当根。

    没有 Message-ID 的（POP3 老信、导入件）用「规范化主题 + 日期」兜底，避免全员挤成一个线程。
    """
    for cand in _refs_of(row):
        hit = c.execute("SELECT thread_id FROM mail_msgs WHERE msgid=? LIMIT 1",
                        (cand,)).fetchone()
        if hit and hit["thread_id"]:
            return hit["thread_id"]
        if hit:
            return cand
    mid = (row.get("msgid") or "").strip()
    if mid:
        return mid
    sub = _norm_subject(row.get("subject"))
    if sub:
        return "s:" + sub
    return "m:%s" % row.get("id")


def _refs_of(row) -> list[str]:
    out = []
    raw = (row.get("refs") or "").strip()
    if raw:
        out += re.findall(r"<[^>]+>", raw) or [x for x in raw.split() if x]
    irt = (row.get("in_reply_to") or "").strip()
    if irt:
        out += re.findall(r"<[^>]+>", irt) or [irt]
    # 去重保序，且去掉自己
    seen, res = set(), []
    for x in out:
        x = x.strip()
        if x and x not in seen and x != (row.get("msgid") or ""):
            seen.add(x)
            res.append(x)
    return res


# ---------------------------------------------------------------- FTS
# unicode61 把一整串中文当成「一个词」，所以「邮件」搜不到「这是一封邮件正文」。
# 解法：入库和查询都按「汉字逐字加空格」切一遍，查询写成短语（"邮 件"）就能命中。
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]")


def _seg(s: str) -> str:
    if not s:
        return ""
    out = []
    for ch in str(s):
        out.append((" " + ch + " ") if _CJK.match(ch) else ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def index_msg(conn, msg_id: int):
    r = conn.execute("SELECT id,subject,from_addr,from_name,body_text,snippet,thread_id,msgid,"
                     "sent_at,in_reply_to,refs,folder_key,account_id FROM mail_msgs WHERE id=?",
                     (msg_id,)).fetchone()
    if not r:
        return
    atts = " ".join(x[0] or "" for x in conn.execute(
        "SELECT filename FROM mail_atts WHERE msg_id=?", (msg_id,)).fetchall())
    conn.execute("DELETE FROM mail_fts WHERE msg_id=?", (msg_id,))
    conn.execute("INSERT INTO mail_fts(msg_id,subject,from_text,body,att_text) VALUES (?,?,?,?,?)",
                 (msg_id, _seg(r["subject"] or ""),
                  _seg(f"{r['from_name'] or ''} {r['from_addr'] or ''}"),
                  _seg((r["body_text"] or "")[:20000]), _seg(atts)))
    if not r["thread_id"]:
        tid = _thread_for(conn, dict(r))
        conn.execute("UPDATE mail_msgs SET thread_id=? WHERE id=?", (tid, msg_id))
    conn.execute("UPDATE mail_msgs SET folder_key=COALESCE(NULLIF(folder_key,''),'inbox') "
                 "WHERE id=?", (msg_id,))


def reindex_all():
    with get_conn() as c:
        c.execute("DELETE FROM mail_fts")
        for r in c.execute("SELECT id FROM mail_msgs").fetchall():
            index_msg(c, r[0])
        c.commit()


# ---------------------------------------------------------------- 文件夹
def folder_list(account_id: int = 0) -> dict:
    """系统文件夹（带未读/总数）+ 自定义文件夹。account_id=0 表示「全部账户」。"""
    with get_conn() as c:
        out = []
        for key, name in SYS_FOLDERS:
            row = _counts(c, key, account_id)
            out.append({"key": key, "name": name, "kind": "system", **row})
        for key, name in VIEWS:
            row = _counts(c, key, account_id, is_view=True)
            out.append({"key": key, "name": name, "kind": "view", **row})
        sql = "SELECT * FROM mail_folders"
        args = []
        if account_id:
            sql += " WHERE account_id IN (0, ?)"
            args.append(account_id)
        sql += " ORDER BY sort, id"
        for f in c.execute(sql, args).fetchall():
            row = _counts(c, f["slug"], account_id)
            out.append({"key": f["slug"], "name": f["name"], "kind": "custom",
                        "id": f["id"], "account_id": f["account_id"], **row})
    return {"items": out}


def _where_for_key(key: str, account_id: int = 0) -> tuple[list[str], list]:
    w, args = [], []
    if account_id:
        w.append("account_id=?")
        args.append(account_id)
    if key == "trash":
        w.append("folder_key='trash'")
    elif key == "starred":
        w.append("starred=1 AND folder_key<>'trash'")
    elif key == "att":
        w.append("has_att=1 AND folder_key<>'trash'")
    elif key == "all":
        w.append("folder_key<>'trash'")
    else:
        w.append("folder_key=?")
        args.append(key)
    return w, args


def _counts(c, key: str, account_id: int = 0, is_view: bool = False) -> dict:
    w, args = _where_for_key(key, account_id)
    clause = " AND ".join(w)
    total = c.execute(f"SELECT COUNT(*) FROM mail_msgs WHERE {clause}", args).fetchone()[0]
    unread = c.execute(f"SELECT COUNT(*) FROM mail_msgs WHERE {clause} AND seen=0",
                       args).fetchone()[0]
    return {"total": total, "unread": unread}


def folder_add(name: str, account_id: int = 0) -> dict:
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "name_required"}
    with get_conn() as c:
        cur = c.execute("INSERT INTO mail_folders(account_id,slug,name) VALUES (?,?,?)",
                        (int(account_id or 0), "", name))
        fid = cur.lastrowid
        slug = "f:%d" % fid
        c.execute("UPDATE mail_folders SET slug=? WHERE id=?", (slug, fid))
        c.commit()
    return {"ok": True, "id": fid, "key": slug, "name": name}


def folder_rename(fid: int, name: str) -> dict:
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_folders WHERE id=?", (fid,)).fetchone()
        if not r:
            return {"ok": False, "error": "not_found"}
        c.execute("UPDATE mail_folders SET name=? WHERE id=?", ((name or "").strip() or r["name"], fid))
        c.commit()
    return {"ok": True, "key": r["slug"]}


def folder_del(fid: int) -> dict:
    """删自定义文件夹：里面的信退回收件箱，不连坐删除。"""
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_folders WHERE id=?", (fid,)).fetchone()
        if not r:
            return {"ok": False, "error": "not_found"}
        n = c.execute("UPDATE mail_msgs SET folder_key='inbox' WHERE folder_key=?",
                      (r["slug"],)).rowcount
        c.execute("DELETE FROM mail_folders WHERE id=?", (fid,))
        c.commit()
    return {"ok": True, "moved_back": n or 0}


def folder_exists(key: str) -> bool:
    if key in SYSTEM_KEYS:
        return True
    if not key:
        return False
    with get_conn() as c:
        return bool(c.execute("SELECT 1 FROM mail_folders WHERE slug=?", (key,)).fetchone())


# ---------------------------------------------------------------- 列表 / 会话
def _fts_query(q: str) -> str:
    """「邮件 报价」→ `"邮 件" AND "报 价"`；英文按前缀匹配。"""
    parts = []
    for tok in re.findall(r"[\w\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]+", q or "")[:8]:
        if _CJK.search(tok):
            parts.append('"' + " ".join(tok) + '"')
        else:
            parts.append('"%s"*' % tok)
    return " AND ".join(parts)


SORTS = {
    "date": "sent_at",
    "subject": "subject",
    "from": "from_addr",
    "size": "size",
    "unread": "seen",
}


def box(folder: str = "inbox", account_id: int = 0, q: str = "",
        unread: bool | None = None, starred: bool | None = None,
        has_att: bool | None = None, date_from: str = "", date_to: str = "",
        threads: bool = True, limit: int = 100, offset: int = 0,
        sort: str = "date", asc: bool = False) -> dict:
    folder = folder or "inbox"
    w, args = _where_for_key(folder, account_id)
    if unread is True:
        w.append("seen=0")
    if starred is True:
        w.append("starred=1")
    if has_att is True:
        w.append("has_att=1")
    if date_from:
        w.append("sent_at>=?")
        args.append(date_from)
    if date_to:
        w.append("sent_at<=?")
        args.append(date_to)
    match = _fts_query(q)
    # 「未读优先」= 先按读没读排，再按时间倒序；其余按列排，同值仍用时间兜底
    col = SORTS.get((sort or "date").lower(), "sent_at")
    direction = "ASC" if asc else "DESC"
    if sort == "unread":
        base = f"seen ASC, sent_at {direction}"
    else:
        base = f"{col} {direction}, sent_at {direction}"
    order_m = "m." + base.replace(", ", ", m.") + f", m.id {direction}"
    order_q = base + f", id {direction}"
    with get_conn() as c:
        if match:
            sql = ("SELECT m.* FROM mail_msgs m JOIN mail_fts f ON f.msg_id=m.id "
                   "WHERE mail_fts MATCH ? AND " + " AND ".join("m." + x for x in w) +
                   " ORDER BY " + order_m + " LIMIT ? OFFSET ?")
            rows = [dict(r) for r in c.execute(sql, [match] + args + [limit, offset]).fetchall()]
            total = c.execute("SELECT COUNT(*) FROM mail_msgs m JOIN mail_fts f ON f.msg_id=m.id "
                              "WHERE mail_fts MATCH ? AND " + " AND ".join("m." + x for x in w),
                              [match] + args).fetchone()[0]
        else:
            sql = ("SELECT * FROM mail_msgs WHERE " + " AND ".join(w) +
                   " ORDER BY " + order_q + " LIMIT ? OFFSET ?")
            rows = [dict(r) for r in c.execute(sql, args + [limit, offset]).fetchall()]
            total = c.execute("SELECT COUNT(*) FROM mail_msgs WHERE " + " AND ".join(w),
                              args).fetchone()[0]
        if threads:
            rows = _group_threads(c, rows)
    shown = len(rows)
    return {"items": rows, "total": total, "threads": bool(threads), "folder": folder,
            "offset": int(offset or 0), "limit": int(limit or 0),
            "has_more": bool(offset + shown < total), "sort": sort, "asc": bool(asc)}


def _group_threads(c, rows: list[dict]) -> list[dict]:
    """按 thread_id 折叠：一行代表一个会话，带条数与未读数，正文用最新那封。"""
    order, buckets = [], {}
    for r in rows:
        tid = r.get("thread_id") or ("m:%s" % r["id"])
        if tid not in buckets:
            buckets[tid] = []
            order.append(tid)
        buckets[tid].append(r)
    out = []
    for tid in order:
        g = buckets[tid]
        head = dict(g[0])
        head["thread_id"] = tid
        head["count"] = len(g)
        head["unread_count"] = sum(1 for x in g if not x["seen"])
        head["ids"] = [x["id"] for x in g]
        head["subjects"] = sorted({(x["subject"] or "(无主题)") for x in g})
        out.append(head)
    return out


def thread(thread_id: str) -> dict:
    with get_conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,subject,from_addr,from_name,sent_at,snippet,seen,starred,has_att "
            "FROM mail_msgs WHERE thread_id=? ORDER BY sent_at ASC, id ASC",
            (thread_id,)).fetchall()]
    return {"items": rows}


# ---------------------------------------------------------------- 单封操作
FLAG_FIELDS = {"seen", "starred", "flagged"}


def set_flags(ids: list[int], **kw) -> dict:
    sets, args = [], []
    for k, v in kw.items():
        if k not in FLAG_FIELDS:
            continue
        sets.append(f"{k}=?")
        args.append(1 if v else 0)
    if not sets or not ids:
        return {"ok": False, "error": "nothing_to_update"}
    ph = ",".join("?" * len(ids))
    with get_conn() as c:
        n = c.execute(f"UPDATE mail_msgs SET {','.join(sets)} WHERE id IN ({ph})",
                      args + list(ids)).rowcount
        c.commit()
    return {"ok": True, "updated": n or 0}


def move(ids: list[int], folder_key: str) -> dict:
    if not ids:
        return {"ok": False, "error": "no_ids"}
    if not folder_exists(folder_key):
        return {"ok": False, "error": "folder_not_found"}
    with get_conn() as c:
        ph = ",".join("?" * len(ids))
        n = c.execute(f"UPDATE mail_msgs SET folder_key=?, deleted_at=NULL WHERE id IN ({ph})",
                      [folder_key] + list(ids)).rowcount
        c.commit()
    return {"ok": True, "moved": n or 0, "folder": folder_key}


def to_trash(ids: list[int]) -> dict:
    if not ids:
        return {"ok": False, "error": "no_ids"}
    with get_conn() as c:
        ph = ",".join("?" * len(ids))
        n = c.execute(f"UPDATE mail_msgs SET folder_key='trash', deleted_at=? WHERE id IN ({ph})",
                      [_now()] + list(ids)).rowcount
        c.commit()
    return {"ok": True, "trashed": n or 0}


def purge(ids: list[int]) -> dict:
    """彻底删除（垃圾箱里再删）。附件文件一并清掉，别留孤文件。"""
    if not ids:
        return {"ok": False, "error": "no_ids"}
    ph = ",".join("?" * len(ids))
    with get_conn() as c:
        paths = [x[0] for x in c.execute(
            f"SELECT path FROM mail_atts WHERE msg_id IN ({ph})", list(ids)).fetchall() if x[0]]
        c.execute(f"DELETE FROM mail_atts WHERE msg_id IN ({ph})", list(ids))
        n = c.execute(f"DELETE FROM mail_msgs WHERE id IN ({ph})", list(ids)).rowcount
        for i in list(ids):
            c.execute("DELETE FROM mail_fts WHERE msg_id=?", (i,))
        c.commit()
    for p in paths:
        try:
            Path(p).unlink()
        except OSError:
            pass
    return {"ok": True, "purged": n or 0}


def batch(ids: list[int], op: str, value=None) -> dict:
    ids = [int(x) for x in (ids or [])]
    if op == "seen":
        return set_flags(ids, seen=bool(value if value is not None else 1))
    if op == "unseen":
        return set_flags(ids, seen=False)
    if op == "star":
        return set_flags(ids, starred=bool(value if value is not None else 1))
    if op == "unstar":
        return set_flags(ids, starred=False)
    if op == "move":
        return move(ids, str(value or ""))
    if op == "trash":
        return to_trash(ids)
    if op == "purge":
        return purge(ids)
    return {"ok": False, "error": "unknown_op", "allowed": ["seen", "unseen", "star", "unstar",
                                                           "move", "trash", "purge"]}


def unread_summary(account_id: int = 0) -> dict:
    w, args = ["folder_key<>'trash'"], []
    if account_id:
        w.append("account_id=?")
        args.append(account_id)
    with get_conn() as c:
        rows = c.execute("SELECT folder_key, COUNT(*) AS n FROM mail_msgs WHERE "
                         + " AND ".join(w) + " AND seen=0 GROUP BY folder_key", args).fetchall()
    return {"items": [{"key": r["folder_key"], "unread": r["n"]} for r in rows],
            "total": sum(r["n"] for r in rows)}


# ---------------------------------------------------------------- 草稿 / 引用
DRAFT_FIELDS = ("to", "cc", "bcc", "subject", "body", "html", "in_reply_to", "refs", "atts")


def draft_save(body: dict) -> dict:
    """草稿 = 一条 folder_key='drafts' 的 mail_msgs，正文塞 draft_json（含附件元信息）。"""
    d = {k: body.get(k) for k in DRAFT_FIELDS if body.get(k) is not None}
    did = int(body.get("id") or 0)
    acc = int(body.get("account_id") or 0)
    payload = json.dumps({"draft": d, "account_id": acc}, ensure_ascii=False)
    subj = (d.get("subject") or "(无主题草稿)")
    text = d.get("body") or ""
    with get_conn() as c:
        if did:
            r = c.execute("SELECT id FROM mail_msgs WHERE id=? AND folder_key='drafts'",
                          (did,)).fetchone()
            if not r:
                return {"ok": False, "error": "draft_not_found"}
            c.execute("UPDATE mail_msgs SET subject=?,snippet=?,body_text=?,draft_json=?,"
                      "sent_at=? WHERE id=?",
                      (subj, re.sub(r"\s+", " ", text)[:240], text, payload, _now(), did))
            c.commit()
            index_msg(c, did)
            c.commit()
            return {"ok": True, "id": did}
        cur = c.execute(
            """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,subject,
                 sent_at,snippet,body_text,seen,draft_json)
               VALUES (?,?,'drafts',?,?,?,?,?,?,?,1,?)""",
            (acc, "inbox", "draft-%d" % int(datetime.now().timestamp() * 1000), "",
             "", subj, _now(), re.sub(r"\s+", " ", text)[:240], text, payload))
        c.commit()
        index_msg(c, cur.lastrowid)
        c.commit()
    return {"ok": True, "id": cur.lastrowid}


def draft_get(did: int) -> dict:
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_msgs WHERE id=? AND folder_key='drafts'",
                      (did,)).fetchone()
    if not r:
        return {"ok": False, "error": "draft_not_found"}
    d = dict(r)
    try:
        payload = json.loads(d.get("draft_json") or "{}")
    except Exception:
        payload = {}
    # 落库时是 {"draft": {...}, "account_id": n}；取出时摊平成写信框直接用的一层
    d["draft"] = payload.get("draft", payload) if isinstance(payload, dict) else {}
    d["draft_account_id"] = (payload or {}).get("account_id") or d.get("account_id") or 0
    return {"ok": True, **d}


def draft_consume(did: int) -> None:
    """发出去了：草稿消失（已发送里已有正文），不做两份。"""
    with get_conn() as c:
        c.execute("DELETE FROM mail_msgs WHERE id=? AND folder_key='drafts'", (did,))
        c.execute("DELETE FROM mail_fts WHERE msg_id=?", (did,))
        c.commit()


def quote_for(msg_id: int, mode: str = "reply") -> dict:
    """回复/全部回复/转发的「收件人 + 主题 + 引用正文」，界面直接填进写信框。"""
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_msgs WHERE id=?", (msg_id,)).fetchone()
        me = c.execute("SELECT email,label FROM mail_accounts ORDER BY id LIMIT 1").fetchone()
    if not r:
        return {"ok": False, "error": "not_found"}
    d = dict(r)
    subject = d.get("subject") or ""
    if mode in ("reply", "reply_all"):
        subject = re.sub(r"(?i)^\s*((re|回复)\s*[:：]\s*)+", "", subject)
        subject = "Re: " + subject
    else:
        subject = re.sub(r"(?i)^\s*((fw|fwd|转发)\s*[:：]\s*)+", "", subject)
        subject = "Fw: " + subject
    to = [d["from_addr"]] if d.get("from_addr") else []
    cc = []
    if mode == "reply_all":
        others = [x.strip() for x in re.split(r"[,;]", d.get("to_addrs") or "") if x.strip()]
        mine = ((me["email"] if me else "") or "").lower()
        cc = [x for x in others if x.lower() != mine and x not in to]
    if mode == "forward":
        to, cc = [], []
    head = (f"-----原始邮件-----\n发件人: {d.get('from_name') or ''} <{d.get('from_addr') or ''}>\n"
            f"发送时间: {d.get('sent_at') or ''}\n收件人: {d.get('to_addrs') or ''}\n"
            f"主题: {d.get('subject') or ''}\n\n")
    quote = head + (d.get("body_text") or "")
    return {"ok": True, "mode": mode, "to": ", ".join(to), "cc": ", ".join(cc),
            "subject": subject, "quote": quote, "in_reply_to": d.get("msgid") or "",
            "refs": ((d.get("refs") or "") + " " + (d.get("msgid") or "")).strip(),
            "msg_id": msg_id}


# ---------------------------------------------------------------- 规则
COND_FIELDS = ("from_contains", "subject_contains", "body_contains", "has_att", "account_id")
ACT_FIELDS = ("move_to", "star", "seen", "trash")


def _rule_row(r) -> dict:
    d = dict(r)
    try:
        d["cond"] = json.loads(d.get("cond_json") or "{}")
    except Exception:
        d["cond"] = {}
    try:
        d["act"] = json.loads(d.get("act_json") or "{}")
    except Exception:
        d["act"] = {}
    return d


def rules_list() -> dict:
    with get_conn() as c:
        rows = [_rule_row(r) for r in c.execute(
            "SELECT * FROM mail_rules ORDER BY enabled DESC, id").fetchall()]
    return {"items": rows}


def rule_save(body: dict) -> dict:
    rid = int(body.get("id") or 0)
    cond = {k: body["cond"][k] for k in COND_FIELDS
            if isinstance(body.get("cond"), dict) and body["cond"].get(k) not in (None, "")}
    act = {k: body["act"][k] for k in ACT_FIELDS
           if isinstance(body.get("act"), dict) and body["act"].get(k) not in (None, "")}
    if not cond:
        return {"ok": False, "error": "cond_required",
                "hint": "至少给一个条件（发件人包含 / 主题包含 / 正文包含 / 带附件 / 指定账户）"}
    if not act:
        return {"ok": False, "error": "act_required",
                "hint": "至少给一个动作（移到某文件夹 / 标星 / 标已读 / 丢垃圾箱）"}
    if act.get("move_to") and not folder_exists(act["move_to"]):
        return {"ok": False, "error": "folder_not_found"}
    name = (body.get("name") or "").strip() or "规则 %s" % _now()[:16]
    with get_conn() as c:
        if rid:
            if not c.execute("SELECT 1 FROM mail_rules WHERE id=?", (rid,)).fetchone():
                return {"ok": False, "error": "not_found"}
            c.execute("UPDATE mail_rules SET name=?,enabled=?,account_id=?,cond_json=?,act_json=? "
                      "WHERE id=?",
                      (name, 1 if body.get("enabled", 1) else 0, int(body.get("account_id") or 0),
                       json.dumps(cond, ensure_ascii=False), json.dumps(act, ensure_ascii=False), rid))
            c.commit()
            return {"ok": True, "id": rid}
        cur = c.execute("INSERT INTO mail_rules(name,enabled,account_id,cond_json,act_json) "
                        "VALUES (?,?,?,?,?)",
                        (name, 1 if body.get("enabled", 1) else 0, int(body.get("account_id") or 0),
                         json.dumps(cond, ensure_ascii=False), json.dumps(act, ensure_ascii=False)))
        c.commit()
    return {"ok": True, "id": cur.lastrowid}


def rule_del(rid: int) -> dict:
    with get_conn() as c:
        n = c.execute("DELETE FROM mail_rules WHERE id=?", (rid,)).rowcount
        c.commit()
    return {"ok": bool(n), "deleted": n or 0}


def _match(cond: dict, row: dict) -> bool:
    def has(hay, needle):
        return (needle or "").lower() in (hay or "").lower()
    if cond.get("account_id") and int(cond["account_id"]) != int(row.get("account_id") or 0):
        return False
    if cond.get("from_contains") and not (has(row.get("from_addr"), cond["from_contains"]) or
                                          has(row.get("from_name"), cond["from_contains"])):
        return False
    if cond.get("subject_contains") and not has(row.get("subject"), cond["subject_contains"]):
        return False
    if cond.get("body_contains") and not has(row.get("body_text"), cond["body_contains"]):
        return False
    if cond.get("has_att") in (True, 1, "1") and not row.get("has_att"):
        return False
    return True


def run_rules(rule_id: int = 0, dry_run: bool = False, limit: int = 500) -> dict:
    """跑规则。默认只跑「没跑过规则」的信（`rules_at IS NULL`），所以同步多少遍都不会重复动作。"""
    with get_conn() as c:
        rules = [_rule_row(r) for r in c.execute(
            "SELECT * FROM mail_rules WHERE enabled=1" + (" AND id=?" if rule_id else "") +
            " ORDER BY id", ([rule_id] if rule_id else [])).fetchall()]
        if not rules:
            return {"ok": True, "rules": 0, "scanned": 0, "hits": [], "dry_run": dry_run}
        rows = [dict(r) for r in c.execute(
            "SELECT id,account_id,from_addr,from_name,subject,body_text,has_att,folder_key,"
            "starred,seen FROM mail_msgs WHERE " +
            ("id IN (SELECT id FROM mail_msgs WHERE rules_at IS NULL)" if not dry_run else "1=1") +
            " ORDER BY sent_at DESC LIMIT ?", (limit,)).fetchall()]
        hits = []
        for rule in rules:
            scoped = [r for r in rows if _match(rule["cond"], r)]
            acted = 0
            for r in scoped:
                if r["folder_key"] == "trash" and rule["act"].get("move_to"):
                    continue
                acted += 1
                if dry_run:
                    continue
                act = rule["act"]
                if act.get("move_to"):
                    c.execute("UPDATE mail_msgs SET folder_key=? WHERE id=?",
                              (act["move_to"], r["id"]))
                    r["folder_key"] = act["move_to"]
                if act.get("star"):
                    c.execute("UPDATE mail_msgs SET starred=1 WHERE id=?", (r["id"],))
                if act.get("seen"):
                    c.execute("UPDATE mail_msgs SET seen=1 WHERE id=?", (r["id"],))
                if act.get("trash"):
                    c.execute("UPDATE mail_msgs SET folder_key='trash',deleted_at=? WHERE id=?",
                              (_now(), r["id"]))
                    r["folder_key"] = "trash"
            hits.append({"rule_id": rule["id"], "name": rule["name"], "matched": acted})
            if not dry_run:
                c.execute("UPDATE mail_rules SET hits=hits+?, last_run_at=? WHERE id=?",
                          (acted, _now(), rule["id"]))
        if not dry_run and rows:
            ph = ",".join("?" * len(rows))
            c.execute(f"UPDATE mail_msgs SET rules_at=? WHERE id IN ({ph})",
                      [_now()] + [r["id"] for r in rows])
        c.commit()
        scanned = len(rows)
    return {"ok": True, "rules": len(rules) if not rule_id else 1, "scanned": scanned,
            "hits": hits, "dry_run": dry_run}


def apply_rules_to_new(account_id: int = 0) -> dict:
    """收信后自动套规则（mail_api 收完信调这一下）。没有规则时开销为零。"""
    try:
        return run_rules()
    except Exception as e:      # 规则出错不能把收信流程带死
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- 导入 / 导出
def import_eml(raw: bytes, account_id: int = 0, folder_key: str = "inbox") -> dict:
    """把一封 .eml 灌进本地库（Foxmail 的「导入邮件」）。走 mail_api 的解析器，保证和收信同口径。"""
    from app import mail_api as MA
    msg = MA._parse_msg(raw)
    text, html, atts = MA._body_of(msg)
    mid = str(msg.get("Message-ID") or "").strip()
    subj = MA._dh(msg.get("Subject"))
    sent = MA._sent_at_of(msg)
    irt = str(msg.get("In-Reply-To") or "").strip()
    refs = str(msg.get("References") or "").strip()
    with get_conn() as c:
        dup = None
        if mid:
            dup = c.execute("SELECT id FROM mail_msgs WHERE msgid=?", (mid,)).fetchone()
        if not dup:
            dup = c.execute("SELECT id FROM mail_msgs WHERE account_id=? AND subject=? AND sent_at=?",
                            (account_id, subj, sent)).fetchone()
        if dup:
            return {"ok": True, "id": dup["id"], "duplicate": True}
        cur = c.execute(
            """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,from_name,
                 to_addrs,subject,sent_at,snippet,body_text,body_html,seen,flagged,has_att,size,
                 in_reply_to,refs)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?,?,?,?)""",
            (int(account_id or 0), "inbox", folder_key,
             "eml-%d" % int(datetime.now().timestamp() * 1000), mid,
             MA._first_addr(msg.get("From")),
             MA._dh(email.utils.parseaddr(str(msg.get("From") or ""))[0]),
             MA._addr_list(msg.get("To")), subj, sent,
             re.sub(r"\s+", " ", text)[:240], text, html,
             1 if atts else 0, len(raw), irt, refs))
        nid = cur.lastrowid
        if atts:
            MA._ingest_atts(nid, atts, conn=c)
        c.commit()
        index_msg(c, nid)
        c.commit()
    run_rules()
    return {"ok": True, "id": nid, "subject": subj, "inline_atts": len(atts or [])}


def export_eml(msg_id: int) -> bytes:
    """导出单封为 .eml（发件人/收件人/主题/时间/正文/附件重组）。"""
    from email.message import EmailMessage
    with get_conn() as c:
        r = c.execute("SELECT * FROM mail_msgs WHERE id=?", (msg_id,)).fetchone()
        atts = c.execute("SELECT filename,mime,path FROM mail_atts WHERE msg_id=? AND is_inline=0",
                         (msg_id,)).fetchall()
    if not r:
        raise KeyError("not_found")
    d = dict(r)
    m = EmailMessage()
    m["From"] = f"{d.get('from_name') or ''} <{d.get('from_addr') or ''}>".strip()
    m["To"] = d.get("to_addrs") or ""
    m["Subject"] = d.get("subject") or ""
    if d.get("sent_at"):
        m["Date"] = d["sent_at"]
    if d.get("msgid"):
        m["Message-ID"] = d["msgid"]
    if d.get("in_reply_to"):
        m["In-Reply-To"] = d["in_reply_to"]
    if d.get("refs"):
        m["References"] = d["refs"]
    m.set_content(d.get("body_text") or "")
    if d.get("body_html"):
        m.add_alternative(d["body_html"], subtype="html")
    for a in atts:
        p = Path(a["path"] or "")
        if p.exists():
            main, _, sub = (a["mime"] or "application/octet-stream").partition("/")
            m.add_attachment(p.read_bytes(), maintype=main or "application",
                             subtype=sub or "octet-stream", filename=a["filename"])
    return bytes(m)


def b64_in(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


ensure()
