"""AI 副驾的 HTTP 面（R23）：会话、消息、技能目录、本机模型状态。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app import ai_copilot, ai_local
from app.db import get_conn

router = APIRouter(prefix="/api/ai", tags=["ai-copilot"])


@router.get("/runtime")
def runtime():
    """本机模型状态：有没有权重、跑没跑起来、调过几次。页面右上角就显示这个。"""
    return ai_local.status()


@router.get("/skills")
def skills():
    return {"count": len(ai_copilot.SKILLS), "skills": ai_copilot.skills_catalog()}


@router.post("/sessions")
def create_session(body: dict | None = None):
    return ai_copilot.create_session((body or {}).get("title", ""))


@router.get("/sessions")
def list_sessions(limit: int = 30):
    return {"sessions": ai_copilot.list_sessions(limit)}


@router.get("/sessions/{sid}")
def session_detail(sid: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")
    return {"session": dict(row), "messages": ai_copilot.history(sid, limit=100),
            "actions": ai_copilot.actions(sid, limit=50)}


@router.post("/sessions/{sid}/messages")
def send_message(sid: int, body: dict):
    """一轮对话：body = {text, deep?}。返回助手消息（含工具卡与耗时）。"""
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text_required")
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")
    user = ai_copilot.add_user_message(sid, text)
    reply = ai_copilot.respond(sid, text, deep=bool(body.get("deep")))
    return {"user": user, "reply": reply}


@router.post("/ask")
def ask_once(body: dict):
    """没有会话也想问一句：内部开一个会话跑完返回（页面首次进入用）。"""
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text_required")
    s = ai_copilot.create_session(text[:24])
    user = ai_copilot.add_user_message(s["id"], text)
    reply = ai_copilot.respond(s["id"], text, deep=bool(body.get("deep")))
    return {"session": s, "user": user, "reply": reply}
