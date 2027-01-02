"""R248：邮箱驱动对话的 HTTP 接口（薄路由，逻辑全在 app/mail_driver.py）。

注意路由顺序：`/api/mail/conv/list|ingest|run` 这些静态段必须写在 `/api/mail/conv/{conv_id}`
之前，否则 FastAPI 会先按 `{conv_id}` 去尝试把 "list" 当整数解析而返回 422。
"""
from __future__ import annotations

from fastapi import APIRouter

from app import mail_driver

router = APIRouter()


@router.get("/api/mail/driver")
def get_driver():
    return {"ok": True, "cfg": mail_driver.cfg()}


@router.post("/api/mail/driver")
def set_driver(body: dict):
    return {"ok": True, "cfg": mail_driver.save_cfg(body or {})}


@router.get("/api/mail/conv/list")
def conv_list(limit: int = 50, status: str = ""):
    return mail_driver.list_convs(limit=limit, status=status)


@router.post("/api/mail/conv/ingest")
def conv_ingest(account_id: int = 0, limit: int = 200):
    return mail_driver.ingest(account_id=account_id, limit=limit)


@router.post("/api/mail/conv/run")
def conv_run(limit: int = 5):
    """立即跑一轮驱动（不看间隔节流），用于「立刻处理待回邮件」按钮。"""
    return mail_driver.run_once(limit=limit)


@router.get("/api/mail/conv/{conv_id}")
def conv_detail(conv_id: int):
    out = mail_driver.detail(conv_id)
    if out.get("ok") is False:
        return out
    out["ok"] = True
    return out


@router.post("/api/mail/conv/{conv_id}/reply")
def conv_reply(conv_id: int, body: dict):
    text = (body or {}).get("text") or ""
    if not text.strip():
        return {"ok": False, "error": "回复内容不能为空"}
    return mail_driver.reply(conv_id, text, by_ai=False,
                             to_override=(body or {}).get("to") or "")


@router.post("/api/mail/conv/{conv_id}/ai")
def conv_ai(conv_id: int):
    return mail_driver.ai_reply(conv_id)


@router.post("/api/mail/conv/{conv_id}/toggle")
def conv_toggle(conv_id: int, body: dict | None = None):
    from app.db import get_conn
    on = 1 if (body or {}).get("ai_enabled", True) else 0
    with get_conn() as conn:
        cur = conn.execute("UPDATE mail_convs SET ai_enabled=? WHERE id=?", (on, conv_id))
        conn.commit()
        if not cur.rowcount:
            return {"ok": False, "error": "会话不存在"}
    return {"ok": True, "ai_enabled": bool(on)}
