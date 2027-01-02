# -*- coding: utf-8 -*-
"""邮件工作台接口（R240）：文件夹 / 列表与会话 / 批量操作 / 草稿 / 引用 / 规则 / 导入导出。

`app/mail_api.py` 保留「和服务器通信」的旧接口（配置、收信、正文、附件、发信），
这里只加客户端侧的本地管理能力。所有动作都是本地库操作，可逆、不涉币。
"""
from __future__ import annotations

import base64
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, UploadFile, File
from fastapi.responses import Response

from app.db import get_conn
from app.mail_workbench import (
    box, batch, draft_consume, draft_get, draft_save, export_eml, folder_add, folder_del,
    folder_list, folder_rename, import_eml, move, purge, quote_for, rule_del, rule_save,
    rules_list, run_rules, set_flags, thread, to_trash, unread_summary,
)

router = APIRouter()


# ---------------------------------------------------------------- 文件夹
@router.get("/api/mail/folders")
def mail_folders(account_id: int = 0):
    return folder_list(account_id)


@router.post("/api/mail/folders")
def mail_folder_add(body: dict = Body(...)):
    r = folder_add(body.get("name") or "", int(body.get("account_id") or 0))
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.patch("/api/mail/folders/{fid}")
def mail_folder_rename(fid: int, body: dict = Body(...)):
    r = folder_rename(fid, body.get("name") or "")
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


@router.delete("/api/mail/folders/{fid}")
def mail_folder_del(fid: int):
    r = folder_del(fid)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


# ---------------------------------------------------------------- 列表 / 会话
@router.get("/api/mail/box")
def mail_box(folder: str = "inbox", account_id: int = 0, q: str = "",
             unread: int = -1, starred: int = -1, has_att: int = -1,
             date_from: str = "", date_to: str = "", threads: int = 1,
             limit: int = 100, offset: int = 0, sort: str = "date", asc: int = 0):
    """统一列表：文件夹/视图 + 关键词（FTS）+ 过滤 + 会话聚合 + 排序分页。"""
    tri = lambda v: None if v < 0 else bool(v)      # noqa: E731
    return box(folder=folder or "inbox", account_id=account_id, q=q, unread=tri(unread),
               starred=tri(starred), has_att=tri(has_att), date_from=date_from,
               date_to=date_to, threads=bool(threads), limit=int(limit), offset=int(offset),
               sort=sort or "date", asc=bool(asc))


@router.get("/api/mail/thread/{thread_id}")
def mail_thread(thread_id: str):
    return thread(thread_id)


# ---------------------------------------------------------------- 单封 / 批量
@router.patch("/api/mail/msg/{msg_id}/flags")
def mail_msg_flags(msg_id: int, body: dict = Body(...)):
    r = set_flags([msg_id], **{k: body.get(k) for k in ("seen", "starred", "flagged")
                               if k in body})
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.post("/api/mail/msg/{msg_id}/move")
def mail_msg_move(msg_id: int, body: dict = Body(...)):
    r = move([msg_id], body.get("folder_key") or "")
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.post("/api/mail/msg/batch")
def mail_msg_batch(body: dict = Body(...)):
    r = batch(body.get("ids") or [], body.get("op") or "", body.get("value"))
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.post("/api/mail/msg/{msg_id}/trash")
def mail_msg_trash(msg_id: int):
    return to_trash([msg_id])


@router.post("/api/mail/msg/{msg_id}/purge")
def mail_msg_purge(msg_id: int):
    return purge([msg_id])


@router.get("/api/mail/msg/{msg_id}/quote")
def mail_msg_quote(msg_id: int, mode: str = "reply"):
    r = quote_for(msg_id, mode)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


@router.get("/api/mail/msg/{msg_id}/eml")
def mail_msg_eml(msg_id: int):
    try:
        raw = export_eml(msg_id)
    except KeyError:
        raise HTTPException(404, {"error": "not_found"})
    return Response(raw, media_type="message/rfc822", headers={
        "Content-Disposition": f'attachment; filename="mail-{msg_id}.eml"'})


@router.get("/api/mail/unread")
def mail_unread(account_id: int = 0):
    return unread_summary(account_id)


# ---------------------------------------------------------------- 发送（带抄送/密送/附件）
@router.post("/api/mail/send_rich")
def mail_send_rich(body: dict = Body(...)):
    """写信框的发送口：抄送、密送、附件、HTML 都比旧 `/api/mail/send` 多。

    atts: `[{"name": "报价单.pdf", "mime": "application/pdf", "b64": "..."}]`
    """
    from app import mail_api as MA
    acc = MA._acct(body.get("account_id"))
    if not acc:
        return {"ok": False, "error": "未配置邮箱账号（先添加账号并填授权码）"}
    to = (body.get("to") or "").strip()
    if not to:
        return {"ok": False, "error": "收件人不能为空"}
    atts = []
    for a in (body.get("atts") or []):
        try:
            atts.append((a.get("name") or "attachment",
                         a.get("mime") or "application/octet-stream",
                         base64.b64decode(a.get("b64") or "")))
        except Exception:
            return {"ok": False, "error": "附件解码失败：%s" % (a.get("name") or "")}
    try:
        mid = MA._smtp_send(acc, to, body.get("cc") or "", body.get("subject") or "(无主题)",
                            body.get("body") or "", body.get("in_reply_to") or "",
                            atts=atts or None, html=body.get("html") or None,
                            bcc=body.get("bcc") or "")
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    with get_conn() as c:
        cur = c.execute(
            """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,from_name,
                 to_addrs,subject,sent_at,snippet,body_text,body_html,seen,has_att)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
            (acc["id"], "sent", "sent", f"local-{mid or int(datetime.now().timestamp())}", mid,
             acc["email"], acc["label"] or acc["email"], to,
             body.get("subject") or "(无主题)",
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             (body.get("body") or "")[:240], body.get("body") or "",
             body.get("html") or None, 1 if atts else 0))
        c.commit()
        try:
            from app.mail_workbench import index_msg
            index_msg(c, cur.lastrowid)
            c.commit()
        except Exception:
            pass
    if body.get("draft_id"):
        draft_consume(int(body["draft_id"]))
    return {"ok": True, "smtp_message_id": mid, "atts": len(atts)}


# ---------------------------------------------------------------- 草稿
@router.post("/api/mail/drafts")
def mail_draft_save(body: dict = Body(...)):
    r = draft_save(body)
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.get("/api/mail/drafts/{did}")
def mail_draft_get(did: int):
    r = draft_get(did)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


@router.post("/api/mail/drafts/{did}/send")
def mail_draft_send(did: int, body: dict = Body(default={})):
    """把草稿发出去：走 mail_api 的 SMTP，成功后草稿转「已发送」并删草稿。"""
    from app import mail_api as MA
    d = draft_get(did)
    if not d.get("ok"):
        raise HTTPException(404, d)
    dr = d.get("draft") or {}
    acc_id = d.get("draft_account_id") or body.get("account_id") or d.get("account_id")
    acc = MA._acct(acc_id)
    if not acc:
        return {"ok": False, "error": "没有可用的邮箱账号（先添加账号并填授权码）"}
    to = dr.get("to") or body.get("to") or ""
    if not to.strip():
        return {"ok": False, "error": "收件人为空"}
    atts = []
    for a in (dr.get("atts") or []):
        try:
            atts.append((a.get("name") or "attachment",
                         a.get("mime") or "application/octet-stream",
                         base64.b64decode(a.get("b64") or "")))
        except Exception:
            return {"ok": False, "error": "草稿里的附件解码失败"}
    try:
        mid = MA._smtp_send(acc, to, dr.get("cc") or "", dr.get("subject") or "(无主题)",
                            dr.get("body") or "", dr.get("in_reply_to") or "",
                            atts=atts or None, html=dr.get("html") or None,
                            bcc=dr.get("bcc") or "")
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    with get_conn() as c:
        c.execute(
            """INSERT INTO mail_msgs(account_id,folder,folder_key,uid,msgid,from_addr,from_name,
                 to_addrs,subject,sent_at,snippet,body_text,body_html,seen,has_att)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)""",
            (acc["id"], "sent", "sent", f"local-{mid or did}", mid,
             acc["email"], acc["label"] or acc["email"], to,
             dr.get("subject") or "(无主题)",
             datetime.now(timezone.utc).isoformat(timespec="seconds"),
             (dr.get("body") or "")[:240], dr.get("body") or "",
             dr.get("html") or None, 1 if dr.get("atts") else 0))
        c.commit()
    draft_consume(did)
    return {"ok": True, "smtp_message_id": mid}


# ---------------------------------------------------------------- 规则
@router.get("/api/mail/rules")
def mail_rules():
    return rules_list()


@router.post("/api/mail/rules")
def mail_rule_save(body: dict = Body(...)):
    r = rule_save(body)
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.delete("/api/mail/rules/{rid}")
def mail_rule_del(rid: int):
    r = rule_del(rid)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


@router.post("/api/mail/rules/run")
def mail_rules_run(body: dict = Body(default={})):
    """body: {id?, dry_run?} —— dry_run 只报命中数，不动邮件（给界面「先看看」用）。"""
    return run_rules(int(body.get("id") or 0), bool(body.get("dry_run")))


# ---------------------------------------------------------------- 导入
@router.post("/api/mail/import")
async def mail_import_file(file: UploadFile = File(...), account_id: int = 0,
                           folder_key: str = "inbox"):
    """上传 .eml 进本地库（Foxmail 的「导入邮件」）。"""
    raw = await file.read()
    if not raw:
        raise HTTPException(400, {"error": "empty"})
    return import_eml(raw, int(account_id or 0), folder_key or "inbox")


@router.post("/api/mail/import_json")
def mail_import_json(body: dict = Body(...)):
    """JSON 入口：`{"eml_base64": "...", "account_id": 0, "folder_key": "inbox"}`。"""
    raw = base64.b64decode(body.get("eml_base64") or "")
    if not raw:
        raise HTTPException(400, {"error": "empty", "hint": "给 eml_base64"})
    return import_eml(raw, int(body.get("account_id") or 0),
                      body.get("folder_key") or "inbox")
