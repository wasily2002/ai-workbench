# -*- coding: utf-8 -*-
"""邮件客户端补齐接口（R250）：签名 / 地址补全 / 附件预览与存到文件 / 邮件头 / 垃圾箱。

和既有分工保持一致：
- `mail_api.py`      —— 和邮件服务器打交道（IMAP/POP3/SMTP、正文、附件原始流）
- `mail_workbench.py`—— 本地客户端的库操作（文件夹、列表、批量、草稿、规则、导入导出）
- 本文件              —— 上面两层兜不住、但 Foxmail 里有的小件（签名、补全、头详情、垃圾箱还原）
"""
from __future__ import annotations

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from app.mail_client import (
    att_path, contact_add, empty_trash, headers, restore, save_att, sig_del, sig_list,
    sig_save, sig_default, suggest,
)

router = APIRouter()


# ---------------------------------------------------------------- 签名
@router.get("/api/mail/signatures")
def mail_signatures():
    return sig_list()


@router.get("/api/mail/signatures/default")
def mail_signature_default():
    return sig_default()


@router.post("/api/mail/signatures")
def mail_signature_save(body: dict = Body(...)):
    r = sig_save(body)
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.delete("/api/mail/signatures/{sid}")
def mail_signature_del(sid: int):
    r = sig_del(sid)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


# ---------------------------------------------------------------- 地址补全 / 通讯录
@router.get("/api/mail/suggest")
def mail_suggest(q: str = "", limit: int = 8):
    """收件人输入框的补全：通讯录 + 历史来往（按次数）。"""
    return suggest(q, limit)


@router.post("/api/mail/contacts/add")
def mail_contact_add(body: dict = Body(...)):
    r = contact_add(body.get("email") or "", body.get("name") or "")
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


# ---------------------------------------------------------------- 附件
@router.get("/api/mail/att/{att_id}/view")
def mail_att_view(att_id: int):
    """R261：附件「直接看」。xlsx/docx/pptx/csv/文本在服务端拆成结构化内容给前端排版；
    图片/PDF 回 `raw`，前端仍走 inline 让浏览器自己画。文件丢了回 `file_gone`。"""
    from app import mail_att_view as V

    r = V.view(att_id)
    if r.get("error") == "not_found":
        raise HTTPException(404, r)
    return r


@router.post("/api/mail/att/{att_id}/refetch")
def mail_att_refetch(att_id: int):
    """附件文件不在了：按这封信回邮箱服务器再拉一次（提示里说的「补拉附件」就是它）。"""
    from app import mail_att_view as V

    r = V.refetch(att_id)
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.get("/api/mail/att/{att_id}/inline")
def mail_att_inline(att_id: int):
    """预览用：不给 Content-Disposition: attachment，浏览器直接显示。"""
    p, a = att_path(att_id)
    if not p:
        raise HTTPException(410 if a.get("error") == "file_gone" else 404, a)
    return FileResponse(str(p), media_type=a.get("mime") or "application/octet-stream")


@router.post("/api/mail/att/{att_id}/save")
def mail_att_save(att_id: int, body: dict = Body(...)):
    """存到文件管理器的某个目录（`dir` 必须是已授权的根或根下的目录）。"""
    r = save_att(att_id, body.get("dir") or "")
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


# ---------------------------------------------------------------- 邮件头 / 垃圾箱
@router.get("/api/mail/msg/{msg_id}/headers")
def mail_headers(msg_id: int):
    r = headers(msg_id)
    if not r.get("ok"):
        raise HTTPException(404, r)
    return r


@router.post("/api/mail/trash/restore")
def mail_trash_restore(body: dict = Body(...)):
    r = restore(body.get("ids") or [])
    if not r.get("ok"):
        raise HTTPException(400, r)
    return r


@router.post("/api/mail/trash/empty")
def mail_trash_empty():
    return empty_trash()
