"""群聊的 HTTP 面（R52）：群、成员、消息。

「把 AI 拉进群」这件事在接口上就三步：建群 → 拉成员 → 发消息；发消息时只有被 @ 的 AI 才会回答。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

import json

from app import group_chat

router = APIRouter(prefix="/api/group", tags=["group-chat"])

_CODES = {"group_not_found": 404, "member_not_found": 404, "model_not_found": 404,
          "name_required": 400, "text_required": 400, "nothing_pending": 409}


def _err(e: group_chat.GroupError):
    raise HTTPException(_CODES.get(e.code, 400), e.code)


@router.get("/groups")
def list_groups(limit: int = 30):
    return {"groups": group_chat.list_groups(limit)}


@router.get("/presets")
def presets():
    """花名册：加人时先选「它是干什么的、能碰哪些工具」。"""
    return {"presets": group_chat.presets()}


@router.post("/groups")
def create_group(body: dict | None = None):
    b = body or {}
    return group_chat.create_group(b.get("name", ""), b.get("topic", ""))


@router.get("/groups/{gid}")
def group_detail(gid: int):
    try:
        return group_chat.group_detail(gid)
    except group_chat.GroupError as e:
        _err(e)


@router.delete("/groups/{gid}")
def delete_group(gid: int):
    try:
        return group_chat.delete_group(gid)
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/members")
def add_member(gid: int, body: dict):
    b = body or {}
    try:
        return group_chat.add_member(gid, b.get("name", ""), b.get("kind", "ai"), b.get("model", ""),
                                     preset=b.get("preset", ""), role=b.get("role", ""),
                                     skills=b.get("skills"))
    except group_chat.GroupError as e:
        _err(e)


@router.delete("/groups/{gid}/members/{mid}")
def remove_member(gid: int, mid: int):
    try:
        return group_chat.remove_member(gid, mid)
    except group_chat.GroupError as e:
        _err(e)


@router.patch("/groups/{gid}/members/{mid}/model")
def set_member_model(gid: int, mid: int, body: dict):
    try:
        return group_chat.set_member_model(gid, mid, (body or {}).get("model", ""))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/messages")
def post_message(gid: int, body: dict):
    b = body or {}
    try:
        return group_chat.post_message(gid, b.get("text", ""), b.get("as_member"))
    except group_chat.GroupError as e:
        _err(e)


@router.post("/groups/{gid}/stream")
def post_stream(gid: int, body: dict):
    """流式发消息（R53）：SSE 推 human / start / plan / tool / delta / pending / msg / end / done。

    用 POST 而不是 EventSource：群里发的是带 `@名字` 的正文，走 query 串既难编码也会进日志。
    前端用 fetch + ReadableStream 读，和副驾那个流式页是同一套写法。
    """
    b = body or {}
    text = b.get("text", "")
    try:
        op = group_chat.open_message(gid, text, b.get("as_member"))   # 先落库：非法就 400，不开流
    except group_chat.GroupError as e:
        _err(e)

    def gen():
        human = {k: op[k] for k in ("id", "role", "content", "member_id")}
        yield _sse({"type": "human", "message": human, "members": op["members"]})
        try:
            ctx = group_chat._context(gid)
            for a in op["targets"]:
                yield _sse({"type": "start", "member_id": a["id"], "name": a["name"], "hue": a["hue"]})
                for ev in group_chat._ask_events(a, text, ctx, gid, confirm=False):
                    yield _sse(ev)
                yield _sse({"type": "end", "member_id": a["id"]})
            yield _sse({"type": "done"})
        except Exception as e:   # 流里出错也要给前端一句人话，否则页面停在「正在想…」
            yield _sse({"type": "error", "error": f"{type(e).__name__}: {e}"})
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _sse(ev: dict) -> str:
    return "data: " + json.dumps(ev, ensure_ascii=False, default=str) + "\n\n"


@router.post("/groups/{gid}/members/{mid}/confirm")
def confirm_member(gid: int, mid: int):
    try:
        return group_chat.confirm_member(gid, mid)
    except group_chat.GroupError as e:
        _err(e)
